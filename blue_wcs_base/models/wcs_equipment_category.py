from odoo import api, fields, models
from odoo.exceptions import ValidationError


class WcsEquipmentCategory(models.Model):
    _name = 'wcs.equipment.category'
    _description = 'Device categories'
    _inherit = ['mail.thread']
    _check_company_auto = True

    name = fields.Char('Category name', required=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    technician_user_id = fields.Many2one('res.users', 'Responsible', default=lambda self: self.env.user)
    color = fields.Integer('Color')
    note = fields.Html('Notes')
    adapter_code = fields.Selection([('simulation', 'Simulated device'), ('hik', 'HikRobot'), ('json', 'JSON interface')], required=True, default='simulation')
    ip_post = fields.Char('IP address', groups='base.group_system')
    submit_path = fields.Char('Task endpoint path', groups='base.group_system', default='/rcs/rtas/api/robot/controller/task/submit')
    app_key = fields.Char('App Key / Token (appId)', groups='base.group_system', copy=False,
                          help='Vendor App Key, appId or an existing token. Entering an appId does not automatically request a token.')
    app_secret = fields.Char('App Secret (appSecret)', groups='base.group_system', copy=False,
                             help='Vendor App Secret or appSecret, paired with the App Key / appId.')
    callback_token = fields.Char('Callback credentials', groups='base.group_system', copy=False)
    equipment_ids = fields.One2many('wcs.equipment', 'category_id', 'Devices')
    equipment_count = fields.Integer('Device count', compute='_compute_counts')
    maintenance_ids = fields.One2many('wcs.request', 'category_id', 'WCS operations')
    maintenance_count = fields.Integer('Operation quantity', compute='_compute_counts')

    @api.depends('equipment_ids', 'maintenance_ids')
    def _compute_counts(self):
        for category in self:
            category.equipment_count = len(category.equipment_ids)
            category.maintenance_count = len(category.maintenance_ids)

    @api.constrains('submit_path')
    def _check_path(self):
        for category in self:
            if category.submit_path and (not category.submit_path.startswith('/') or category.submit_path.startswith('//') or '?' in category.submit_path or '#' in category.submit_path):
                raise ValidationError(self.env._('Use a relative device API path starting with one slash.'))

    def write(self, vals):
        result = super().write(vals)
        if 'adapter_code' in vals:
            self.equipment_ids.write({'adapter_code': vals['adapter_code']})
        return result
