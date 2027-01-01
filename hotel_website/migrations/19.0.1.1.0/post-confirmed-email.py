def migrate(cr, version):
    """Accounts from before the email check keep booking as they did."""
    cr.execute("""
        UPDATE res_users u SET hotel_confirmed_email = p.email_normalized
          FROM res_partner p WHERE p.id = u.partner_id AND u.share AND p.email_normalized IS NOT NULL
    """)
