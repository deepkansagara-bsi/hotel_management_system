from datetime import timedelta

from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.addons.hotel_base.models.hotel_frontdesk import one_hotel
from odoo.exceptions import AccessError, UserError
from odoo.tools import html2plaintext, plaintext2html

from .hotel_room_sale import MAX_QUANTITY, ROOM_SALES

TASK_TYPES = [
    ('checkout', 'Checkout Clean'), ('stayover', 'Stay-over'),
    ('deep', 'Deep Clean'), ('inspection', 'Inspection'),
]
TASK_STATES = [('todo', 'To Do'), ('in_progress', 'In Progress'), ('done', 'Done'), ('inspected', 'Inspected')]
PRIORITIES = [('0', 'Normal'), ('1', 'High'), ('2', 'Urgent')]
# Room housekeeping state set by each task state (inspection tasks only set "inspected").
ROOM_STATES = {'in_progress': 'cleaning', 'done': 'clean', 'inspected': 'inspected'}


class HotelHousekeepingTask(models.Model):
    _name = 'hotel.housekeeping.task'
    _description = 'Housekeeping Task'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'scheduled_date desc, priority desc, id desc'
    _rec_names_search = ['room_id']

    room_id = fields.Many2one('hotel.room', required=True, index=True, ondelete='cascade', tracking=True)
    floor_id = fields.Many2one(related='room_id.floor_id', store=True)
    room_type_id = fields.Many2one(related='room_id.room_type_id')
    company_id = fields.Many2one(related='room_id.company_id', store=True)
    task_type = fields.Selection(TASK_TYPES, string="Type", required=True, default='checkout', tracking=True)
    user_id = fields.Many2one(
        'res.users', string="Assigned To", index=True, tracking=True,
        domain="[('share', '=', False), ('company_ids', 'in', company_id)]")
    priority = fields.Selection(PRIORITIES, default='0', tracking=True)
    state = fields.Selection(
        TASK_STATES, default='todo', required=True, index=True, tracking=True, copy=False, group_expand=True)
    scheduled_date = fields.Date(default=lambda self: self.env.company._hotel_today(), required=True, index=True)
    date_start = fields.Datetime(string="Started", readonly=True, copy=False)
    date_end = fields.Datetime(string="Finished", readonly=True, copy=False)
    duration = fields.Float(compute='_compute_duration', store=True, help="Cleaning time in hours.")
    checklist_ids = fields.One2many('hotel.housekeeping.checklist.item', 'task_id', string="Checklist", copy=True)
    checklist_progress = fields.Integer(compute='_compute_checklist_progress')
    note = fields.Html(string="Notes")
    linen_moved = fields.Boolean(string="Linen Sent to the Laundry", readonly=True, copy=False)
    photo_ids = fields.Many2many('ir.attachment', string="Photos")

    @api.depends('room_id.name', 'task_type')
    def _compute_display_name(self):
        types = dict(self._fields['task_type']._description_selection(self.env))
        for task in self:
            task.display_name = f"{task.room_id.name or ''} · {types.get(task.task_type, '')}"

    @api.depends('date_start', 'date_end')
    def _compute_duration(self):
        for task in self:
            done = task.date_start and task.date_end
            task.duration = (task.date_end - task.date_start).total_seconds() / 3600 if done else 0.0

    @api.depends('checklist_ids.is_done')
    def _compute_checklist_progress(self):
        for task in self:
            items = task.checklist_ids
            task.checklist_progress = 100 * len(items.filtered('is_done')) // len(items) if items else 0

    @api.model_create_multi
    def create(self, vals_list):
        tasks = super().create(vals_list)
        templates = self.env['hotel.housekeeping.checklist.item'].sudo().search([('task_id', '=', False)])
        for task in tasks.filtered(lambda t: not t.checklist_ids):
            task.checklist_ids = [
                Command.create({'name': item.name, 'sequence': item.sequence})
                for item in templates if item.task_type == task.task_type
            ]
        tasks._raise_arrival_priority()
        return tasks

    def write(self, vals):
        if vals.get('state') == 'inspected' and not self.env.user.has_group('hotel_base.group_hotel_receptionist'):
            raise AccessError(self.env._("Only a supervisor can mark a room as inspected."))
        res = super().write(vals)
        if room_state := ROOM_STATES.get(vals.get('state')):
            tasks = self if room_state == 'inspected' else self.filtered(lambda t: t.task_type != 'inspection')
            # Housekeepers may not edit rooms; their task drives the room status.
            tasks.room_id.sudo().housekeeping_state = room_state
        if vals.get('state') in ('done', 'inspected'):
            self._hotel_send_linen()
        return res

    def _hotel_send_linen(self):
        """A cleaned room got fresh linen: its set goes from the shelf to the laundry, once per cleaning."""
        tasks = self.sudo().filtered(lambda task: task.task_type != 'inspection' and not task.linen_moved)
        tasks.linen_moved = True
        for task in tasks:
            places = task.company_id._hotel_stock_places()
            if not places:
                continue
            for supply in self.env['hotel.room.supply'].sudo().search(
                    [('room_type_id', '=', task.room_type_id.id), ('kind', '=', 'linen')]):
                self.env['stock.move']._hotel_move(
                    supply.product_id, supply.quantity, places['linen'], places['laundry'], task.company_id,
                    origin=task.display_name)

    def _raise_arrival_priority(self):
        arriving = self.room_id._get_arriving_today()
        self.filtered(lambda t: t.room_id in arriving and t.priority != '2').priority = '2'

    # ------------------------------------------------------------------
    # Actions (form buttons and housekeeping board)
    # ------------------------------------------------------------------
    def action_start(self):
        tasks = self._hotel_still_open(('todo',))
        tasks.write({'state': 'in_progress', 'date_start': fields.Datetime.now(), 'date_end': False})
        tasks.filtered(lambda t: not t.user_id).user_id = self.env.user

    def action_done(self):
        self._hotel_still_open(('todo', 'in_progress')).write({'state': 'done', 'date_end': fields.Datetime.now()})

    def _hotel_still_open(self, states):
        """The tasks of ``self`` this step still applies to: a tap on an old screen, or sent late by a phone without
        signal, leaves finished work as it is. A colleague's room is refused in words a housekeeper understands."""
        if not self.env.su and not self.env.user.has_group('hotel_base.group_hotel_receptionist'):
            # sudo: the record rule hides a colleague's task, its room and name are what the message needs
            if taken := self.sudo().filtered(lambda t: t.user_id and t.user_id != self.env.user)[:1]:
                raise AccessError(self.env._(
                    "Room %(room)s is with %(name)s now.", room=taken.room_id.name, name=taken.user_id.name))
        return self.filtered(lambda t: t.state in states)

    def action_inspect(self):
        if stale := self.filtered(lambda task: task._has_newer_task()):
            raise UserError(self.env._(
                "Room %s has a newer task. Inspect the room when that one is done.", stale[0].room_id.name))
        self.state = 'inspected'

    def _has_newer_task(self):
        """A task of the same room was created after this one: the room's state follows that one."""
        self.ensure_one()
        return bool(self.sudo().search_count([('room_id', '=', self.room_id.id), ('id', '>', self.id)], limit=1))

    def _create_issue_request(self, description=None, photos=None, block_room=False, confirm_block=False):
        """Maintenance request for the room of this task; ``photos`` (default: the task photos) are copied onto it."""
        self.ensure_one()
        request = self.env['maintenance.request'].create({
            'name': self.env._("Room %s: issue found during housekeeping", self.room_id.name),
            'hotel_room_id': self.room_id.id,
            'description': description or self.note,
            'hotel_block_room': block_room,
            'hotel_block_confirmed': confirm_block,
        })
        (self.photo_ids if photos is None else photos).copy({'res_model': request._name, 'res_id': request.id})
        self.message_post(body=Markup("%s %s") % (self.env._("Issue reported:"), request._get_html_link()))
        return request

    def action_report_issue(self):
        """Create a maintenance request for the room, prefilled with the task notes and photos."""
        request = self._create_issue_request()
        return {
            'type': 'ir.actions.act_window',
            'res_model': request._name,
            'res_id': request.id,
            'views': [(False, 'form')],
        }

    def action_report_issue_photos(self, description, photos, block_room=False, confirm_block=False):
        """Phone screen: report an issue with the photos taken in the room. ``photos`` is a list of {name, datas}.
        ``confirm_block`` None: the phone had no signal to ask who is hit; a room with guests is then reported but not
        blocked, and the front desk is told."""
        self.ensure_one()
        self.check_access('write')
        attachments = self.env['ir.attachment'].create([{
            'name': photo['name'], 'datas': photo['datas'], 'res_model': self._name, 'res_id': self.id,
        } for photo in photos])
        self.photo_ids = [Command.link(a.id) for a in attachments]
        room = self.room_id
        unasked = block_room and confirm_block is None and room._hotel_stay_warning()
        request = self._create_issue_request(
            plaintext2html(description or ''), attachments, block_room and not unasked, bool(confirm_block))
        if unasked:
            text = self.env._("Reported without signal as not usable. The room is not blocked yet. %s", unasked)
            request.message_post(body=text)
            self.env['hotel.frontdesk']._hotel_live(
                'maintenance', self.env._("Room %s: block it?", room.name), text, record=request, room=room, tone='danger')
        return request.id

    def action_block_warning(self):
        """Phone screen: who is hit when the room of this task is blocked (empty text when nobody)."""
        self.ensure_one()
        return self.room_id._hotel_stay_warning()

    def action_toggle_dnd(self, value=None):
        """Phone screen: the do-not-disturb sign on the door of the room, kept on the stay of the guest in house.
        ``value``: what the phone shows; without it the sign is turned over."""
        self.ensure_one()
        self.check_access('write')
        # sudo: housekeepers may flag the sign without access to bookings
        line = self.env['hotel.booking.line'].sudo().search(
            [('room_id', '=', self.room_id.id), ('state', '=', 'checked_in')], limit=1)
        if not line:
            raise UserError(self.env._("Nobody is staying in room %s.", self.room_id.name))
        line.do_not_disturb = not line.do_not_disturb if value is None else value
        return line.do_not_disturb

    # ------------------------------------------------------------------
    # Phone screen: minibar, laundry and finds in the room
    # ------------------------------------------------------------------
    def _hotel_stay(self):
        """The stay that what is used or found in the room of this task belongs to (superuser record)."""
        return self.env['hotel.booking.line']._hotel_room_stay(
            self.room_id, self.task_type == 'checkout' and self.create_date)

    def action_room_sale(self, items, token):
        """``items``: [[product id, quantity]] counted in the room of this task, onto the bill of its guest."""
        self.ensure_one()
        self.check_access('write')
        Sale = self.env['hotel.room.sale']
        token = str(token)[:40]
        if Sale.sudo().search_count([('token', '=', token), ('user_id', '=', self.env.uid)], limit=1):
            return
        quantities = {}
        for product_id, quantity in items:
            product = self.env['product.product'].search([
                ('id', '=', int(product_id)), ('hotel_room_sale', '!=', False),
                ('company_id', 'in', (self.company_id.id, False))])
            if not product or not 0 < int(quantity) <= MAX_QUANTITY:
                raise UserError(self.env._("That cannot be counted in a room."))
            quantities[product] = int(quantity)
        stay = self._hotel_stay()
        lately = fields.Datetime.now() - timedelta(days=2)
        if not quantities or not stay or (stay.state == 'checked_out' and stay.check_out < lately):
            raise UserError(self.env._(
                "No guest is staying in room %s, or left it lately. Tell the front desk.", self.room_id.name))
        Sale._hotel_sell(stay, self.room_id, quantities, token)

    def action_room_sale_undo(self, token):
        self.ensure_one()
        self.check_access('write')
        self.env['hotel.room.sale']._hotel_undo(str(token)[:40])

    @api.model
    def action_found_item(self, values, task_id=False):
        """"Found something": ``values`` = {name, category, location, room, photo (base64)}; the room of ``task_id``, or
        the room number typed for a find elsewhere."""
        if not self.env.user.has_group('hotel_housekeeping.group_hotel_housekeeper'):
            raise AccessError(self.env._("Only hotel staff record finds."))
        task = self.browse(task_id or [])
        task.check_access('read')
        place = (values.get('room') or '').strip()
        room = task.room_id or self.env['hotel.room'].search(
            [('name', '=ilike', place), ('company_id', '=', self.env.company.id)], limit=1)
        Item = self.env['hotel.lost.item']
        category = values.get('category') if values.get('category') in dict(Item._fields['category'].selection) else 'other'
        item = Item.sudo().create({
            'name': (values.get('name') or '').strip()[:80] or self.env._("Found item"),
            'category': category,
            'description': False if room or not place else self.env._("Found at: %s", place[:80]),
            'location': (values.get('location') or '').strip()[:80],
            'image_1920': values.get('photo') or False,
            'room_id': room.id,
            'booking_id': task._hotel_stay().booking_id.id if task else False,
            'company_id': (room.company_id or self.env.company).id,
        })
        self.env['hotel.frontdesk']._hotel_live(
            'lost', self.env._("Found: %s", item.name),
            " · ".join(filter(None, (room.name and self.env._("Room %s", room.name), item.partner_id.name))),
            record=item, room=room, booking=item.booking_id)
        return item.id

    @api.model
    def _hotel_room_sale_catalog(self, positions):
        """The things a housekeeper counts in a room, by kind, with the price on the guest's bill: taxes depend on the
        guest, so one price per fiscal position of the guests of these rooms (0: none)."""
        company = self.env.company
        catalog = {kind: [] for kind, _label in ROOM_SALES}
        for product in self.env['product.product'].search(
                [('hotel_room_sale', '!=', False), ('company_id', 'in', (company.id, False))], order='default_code, id'):
            catalog[product.hotel_room_sale].append({
                'id': product.id, 'name': product.name,
                'prices': {position.id or 0: product.sudo()._hotel_taxed(product.lst_price, fiscal_position=position or None)
                           for position in [self.env['account.fiscal.position'], *positions]},
                'image': f'/web/image/product.product/{product.id}/image_256' if product.image_128 else False,
            })
        return catalog

    @api.model
    def _cron_daily_tasks(self):
        """Stay-over cleaning for occupied rooms, and arrival-day priority for open tasks, hotel by hotel on its own day."""
        def plan(env):
            Task, hotel = env['hotel.housekeeping.task'], [('company_id', '=', env.company.id)]
            today = Task.env.company._hotel_today()
            occupied = env['hotel.room'].search(hotel).filtered(lambda r: r.occupancy_state == 'occupied')
            open_tasks = Task.search(hotel + [('state', 'in', ('todo', 'in_progress'))])
            planned = Task.search(hotel + [('task_type', '=', 'stayover'), ('scheduled_date', '=', today)])
            rooms = occupied - (open_tasks | planned).room_id
            rooms.housekeeping_state = 'dirty'
            Task.create([{'room_id': room.id, 'task_type': 'stayover'} for room in rooms])
            open_tasks._raise_arrival_priority()
        self.env['hotel.owner.report']._each_hotel(self.env._("Daily housekeeping"), plan)

    @api.model
    @one_hotel
    def get_my_rooms_data(self):
        """Phone screen: the user's open rooms in working order (arrivals, departures, stay-overs), the rooms finished
        today, and for supervisors the rooms waiting for inspection."""
        user = self.env.user
        today = self.env.company._hotel_today()
        day_start = self.env['hotel.booking.line']._hotel_datetime(today, 0)
        mine = [('user_id', 'in', (user.id, False))]
        open_tasks = self.search(mine + [('state', 'in', ('todo', 'in_progress')), ('task_type', '!=', 'inspection'),
                                         ('scheduled_date', '<=', today)])
        finished = self.search([('user_id', '=', user.id), ('state', 'in', ('done', 'inspected')),
                                ('date_end', '>=', day_start)], order='date_end desc')
        is_supervisor = user.has_group('hotel_base.group_hotel_receptionist')
        to_inspect = self.search([
            '|', ('state', '=', 'done'), '&', ('task_type', '=', 'inspection'), ('state', 'in', ('todo', 'in_progress')),
        ]).filtered(lambda task: not task._has_newer_task()) if is_supervisor else self.browse()
        cards = self._my_room_cards(open_tasks | finished | to_inspect, today)

        rank = {'arriving': 0, 'leaving': 1, 'stayover': 2, 'other': 3}
        open_tasks = open_tasks.sorted(lambda t: (
            rank[cards[t.id]['group']], cards[t.id]['dnd'], t.state != 'in_progress', -int(t.priority),
            t.floor_id.sequence, t.room_id.sequence, t.room_id.name))
        to_inspect = to_inspect.sorted(lambda t: (
            not cards[t.id]['arrive'], -int(t.priority), t.floor_id.sequence, t.room_id.sequence, t.room_id.name))
        return {
            'name': user.name,
            'is_supervisor': is_supervisor,
            'today': fields.Date.to_string(today),
            'catalog': self._hotel_room_sale_catalog(self.env['account.fiscal.position'].sudo().browse(
                {card['tax_key'] for card in cards.values() if card['tax_key']})),
            'currency_id': self.env.company.currency_id.id,
            'stock': self.env['hotel.room.supply']._hotel_phone_data(),
            'open': [cards[task.id] for task in open_tasks],
            'finished': [cards[task.id] for task in finished],
            'inspect': [cards[task.id] for task in to_inspect],
        }

    def _my_room_cards(self, tasks, today):
        """Phone screen card of each task by task id: the task, its checklist and what the room's guests do today."""
        types = dict(self._fields['task_type']._description_selection(self.env))
        Line = self.env['hotel.booking.line'].sudo()
        stays = Line.search([
            ('room_id', 'in', tasks.room_id.ids), '|', ('state', '=', 'checked_in'), '&', ('state', '=', 'confirmed'),
            ('check_in', '>=', Line._hotel_datetime(today, 0)),
            ('check_in', '<', Line._hotel_datetime(today + timedelta(days=1), 0)),
        ])
        sales = self.env['hotel.room.sale'].sudo().search([('room_id', 'in', tasks.room_id.ids), ('date', '=', today)])
        cards = {}
        for task in tasks:
            room_stays = stays.filtered(lambda s: s.room_id == task.room_id)
            current = room_stays.filtered(lambda s: s.state == 'checked_in')[:1]
            arriving = room_stays.filtered(lambda s: s.state == 'confirmed')[:1]
            leaving = bool(current) and current._hotel_local_date(current.check_out) <= today
            if arriving:
                group = 'arriving'
            elif task.task_type == 'checkout' or leaving:
                group = 'leaving'
            elif task.task_type == 'stayover' or current:
                group = 'stayover'
            else:
                group = 'other'
            cards[task.id] = {
                'id': task.id,
                'room': task.room_id.name,
                'room_type': task.room_type_id.name,
                'floor': task.floor_id.name or self.env._("No floor"),
                'task_type': task.task_type,
                'type': types[task.task_type],
                'state': task.state,
                'priority': int(task.priority),
                'group': group,
                'arrive': fields.Datetime.to_string(arriving.check_in) if arriving else False,
                'in_house': bool(current),
                'leaving': leaving,
                'leave': fields.Datetime.to_string(current.check_out) if current else False,
                'dnd': bool(current.do_not_disturb) and not leaving,
                'note': html2plaintext(task.note or '').strip(),
                'issue_count': task.room_id.maintenance_request_count,
                'user_name': task.user_id.name,
                'minutes': round(task.duration * 60),
                'lantern': (current or arriving).booking_id._hotel_lantern()['url'] if current or arriving else False,
                # What is counted goes to this guest, also when they have just left: their taxes price the tiles
                'tax_key': (current or task._hotel_stay()).booking_id.folio_id.fiscal_position_id.id or 0,
                'counted': sales.filtered(lambda s: s.room_id == task.room_id)._hotel_summary(),
                'checklist': [{'id': i.id, 'name': i.name, 'done': i.is_done} for i in task.checklist_ids],
            }
        return cards

    @api.model
    @one_hotel
    def get_board_data(self):
        """Rooms with their status and current task for the housekeeping board."""
        rooms = self.env['hotel.room'].search([], order='floor_id, sequence, name')
        # Everyone sees who works on which room; the record rule still guards task edits.
        tasks = self.sudo().search([('room_id', 'in', rooms.ids), ('state', '!=', 'inspected')], order='id desc')
        current = {}
        for task in tasks:
            current.setdefault(task.room_id.id, task)
        arriving = rooms._get_arriving_today()
        day_start = self.env['hotel.booking.line']._hotel_datetime(self.env.company._hotel_today(), 0)
        lanterns = {}
        for stay in self.env['hotel.booking.line'].sudo().search([
                ('room_id', 'in', rooms.ids), '|', ('state', '=', 'checked_in'), '&', ('state', '=', 'confirmed'),
                ('check_in', '>=', day_start), ('check_in', '<', day_start + timedelta(days=1))], order='state desc'):
            lanterns[stay.room_id.id] = stay.booking_id._hotel_lantern()['url']  # the guest in house comes last and wins
        occupancy = dict(rooms._fields['occupancy_state']._description_selection(self.env))
        types = dict(self._fields['task_type']._description_selection(self.env))
        is_supervisor = self.env.user.has_group('hotel_base.group_hotel_receptionist')
        result = []
        for room in rooms.sudo():
            task = current.get(room.id)
            if task and task.state == 'done' and room.housekeeping_state == 'inspected':
                task = None  # a newer task was inspected: nothing left to do here
            result.append({
                'id': room.id,
                'name': room.name,
                'room_type_id': room.room_type_id.id,
                'room_type': room.room_type_id.name,
                'floor_id': room.floor_id.id or 0,
                'floor': room.floor_id.name or self.env._("No floor"),
                'state': room.housekeeping_state,
                'occupancy': room.occupancy_state,
                'occupancy_label': occupancy[room.occupancy_state],
                'arrival_today': room in arriving,
                'issue_count': room.maintenance_request_count,
                'lantern': lanterns.get(room.id, False),
                'task': task and {
                    'id': task.id,
                    'type': types[task.task_type],
                    'state': task.state,
                    'priority': int(task.priority),
                    'user_id': task.user_id.id,
                    'user_name': task.user_id.name,
                    'progress': task.checklist_progress,
                    'can_edit': is_supervisor or task.user_id.id in (False, self.env.uid),
                },
            })
        return {'rooms': result, 'is_supervisor': is_supervisor, 'uid': self.env.uid}


class HotelHousekeepingChecklistItem(models.Model):
    """Checklist line of a task. Lines without a task are the per-type templates copied to new tasks."""
    _name = 'hotel.housekeeping.checklist.item'
    _description = 'Housekeeping Checklist Item'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    task_id = fields.Many2one('hotel.housekeeping.task', index=True, ondelete='cascade')
    task_type = fields.Selection(TASK_TYPES, string="Task Type", help="Template: added to every new task of this type.")
    is_done = fields.Boolean(string="Done")
