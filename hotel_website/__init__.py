from . import controllers, models


def _post_init_hook(env):
    """Make the hotel home page the homepage and give the default website the hotel's menu."""
    website = env.ref('website.default_website', raise_if_not_found=False)
    if not website:
        return
    website.homepage_url = '/hotel'
    website.menu_id.child_id.filtered(lambda menu: menu.url in ('/', '/contactus')).unlink()
    env['website.menu'].create([
        {'name': name, 'url': url, 'sequence': sequence, 'parent_id': website.menu_id.id, 'website_id': website.id}
        for sequence, (name, url) in enumerate((
            ('Rooms', '/rooms'), ('Day Use', '/day-use'), ('Restaurant & Bar', '/restaurant-bar'), ('Contact', '/contact'),
            ('My Booking', '/my-booking'),
        ), start=10)
    ])
