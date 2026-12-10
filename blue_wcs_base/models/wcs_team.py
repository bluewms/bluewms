from odoo import fields, models


class WcsTeam(models.Model):
    _name = 'wcs.team'
    _description = 'Operation teams'
    _check_company_auto = True
    _order = 'sequence,id'

    name = fields.Char('Team name', required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    member_ids = fields.Many2many('res.users', string='Team members')
    category_id = fields.Many2one('wcs.equipment.category', 'Device categories', check_company=True)
    sequence = fields.Integer('Sequence', default=20)
    color = fields.Integer('Color')
