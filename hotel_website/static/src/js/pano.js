import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";

const VERTEX = "attribute vec2 p;varying vec2 v;void main(){v=p;gl_Position=vec4(p,0.,1.);}";
const FRAGMENT = `precision highp float;varying vec2 v;uniform sampler2D t;uniform float yaw,pitch,fov,ratio;
void main(){
  vec3 d=normalize(vec3(v.x*ratio*fov,v.y*fov,-1.));
  float c=cos(pitch),s=sin(pitch);d=vec3(d.x,c*d.y-s*d.z,s*d.y+c*d.z);
  float lon=atan(d.x,-d.z)+yaw,lat=asin(clamp(d.y,-1.,1.));
  gl_FragColor=texture2D(t,vec2(fract(lon/6.2831853+.5),.5-lat/3.14159265));
}`;

/** Look around an equirectangular 360° photo. Loads when scrolled into view; the still image stays without WebGL. */
export class HotelPano extends Interaction {
    static selector = ".hw-pano";
    dynamicContent = {
        canvas: {
            "t-on-pointerdown": this.onDown,
            "t-on-pointermove": this.onMove,
            "t-on-pointerup": this.onUp,
            "t-on-pointercancel": this.onUp,
            "t-on-keydown": this.onKey,
        },
        "[data-name]": { "t-on-click": this.onScene },
        _window: { "t-on-resize": this.throttled(this.draw) },
    };

    start() {
        this.canvas = this.el.querySelector("canvas");
        this.yaw = 0;
        this.pitch = 0;
        const observer = new IntersectionObserver((entries) => {
            if (entries.some((entry) => entry.isIntersecting)) {
                observer.disconnect();
                this.load(this.el.dataset.src);
            }
        }, { rootMargin: "300px" });
        observer.observe(this.el);
        this.registerCleanup(() => {
            observer.disconnect();
            cancelAnimationFrame(this.frame);
        });
    }

    initGl() {
        const gl = this.canvas.getContext("webgl", { antialias: false });
        if (!gl) {
            return false;
        }
        const program = gl.createProgram();
        for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
            const shader = gl.createShader(type);
            gl.shaderSource(shader, source);
            gl.compileShader(shader);
            gl.attachShader(program, shader);
        }
        gl.linkProgram(program);
        if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
            return false;
        }
        gl.useProgram(program);
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(0);
        gl.bindAttribLocation(program, 0, "p");
        gl.vertexAttribPointer(gl.getAttribLocation(program, "p"), 2, gl.FLOAT, false, 0, 0);
        this.uniforms = Object.fromEntries(
            ["yaw", "pitch", "fov", "ratio"].map((name) => [name, gl.getUniformLocation(program, name)])
        );
        gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
        for (const [key, value] of [
            [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE],
            [gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
        ]) {
            gl.texParameteri(gl.TEXTURE_2D, key, value);
        }
        this.gl = gl;
        return true;
    }

    load(src) {
        if (!this.gl && !this.initGl()) {
            this.el.querySelector(".hw-pano__hint").remove();
            return;
        }
        this.loading = src;
        const image = new Image();
        image.onload = () => {
            if (this.loading !== src || this.isDestroyed) {
                return;
            }
            const { gl } = this;
            const most = gl.getParameter(gl.MAX_TEXTURE_SIZE);
            let picture = image;
            if (image.width > most) { // older phones take 4096 pixels at most
                picture = Object.assign(document.createElement("canvas"), { width: most, height: most / 2 });
                picture.getContext("2d").drawImage(image, 0, 0, most, most / 2);
            }
            gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, picture);
            this.yaw = this.pitch = 0;
            this.draw();
            this.el.classList.add("is-live");
        };
        image.src = src;
    }

    draw() {
        if (!this.gl) {
            return;
        }
        const { gl, canvas, uniforms } = this;
        const scale = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = canvas.clientWidth * scale;
        canvas.height = canvas.clientHeight * scale;
        gl.viewport(0, 0, canvas.width, canvas.height);
        const ratio = canvas.width / canvas.height;
        // About 85° across on wide screens, at most 75° high on narrow ones
        this.fov = Math.min(Math.tan(0.74) / ratio, Math.tan(0.65));
        gl.uniform1f(uniforms.yaw, this.yaw);
        gl.uniform1f(uniforms.pitch, this.pitch);
        gl.uniform1f(uniforms.fov, this.fov);
        gl.uniform1f(uniforms.ratio, ratio);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
    }
    turn(yaw, pitch) {
        this.yaw += yaw;
        this.pitch = Math.min(Math.max(this.pitch + pitch, -0.9), 0.9);
        cancelAnimationFrame(this.frame);
        this.frame = requestAnimationFrame(() => this.draw());
    }

    onDown(ev) {
        this.from = [ev.clientX, ev.clientY];
        this.canvas.setPointerCapture(ev.pointerId);
    }
    onMove(ev) {
        if (!this.from || !this.fov) {
            return;
        }
        const perPixel = (2 * this.fov) / this.canvas.clientHeight;
        this.turn((this.from[0] - ev.clientX) * perPixel, (ev.clientY - this.from[1]) * perPixel);
        this.from = [ev.clientX, ev.clientY];
    }
    onUp() {
        this.from = null;
    }
    onKey(ev) {
        const step = { ArrowLeft: [-0.12, 0], ArrowRight: [0.12, 0], ArrowUp: [0, 0.1], ArrowDown: [0, -0.1] }[ev.key];
        if (step) {
            ev.preventDefault();
            this.turn(...step);
        }
    }
    onScene(ev) {
        const button = ev.currentTarget;
        for (const other of this.el.querySelectorAll("[data-name]")) {
            other.setAttribute("aria-pressed", String(other === button));
        }
        this.canvas.setAttribute("aria-label", _t("360 degree view of the %s. Use the arrow keys to look around.", button.dataset.name));
        this.load(button.dataset.src);
    }
}
registry.category("public.interactions").add("hotel_website.pano", HotelPano);
