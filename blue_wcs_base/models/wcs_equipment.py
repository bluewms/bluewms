from urllib.parse import urlsplit

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class WcsEquipment(models.Model):
    _name = 'wcs.equipment'
    _description = 'WCS device connection'
    _check_company_auto = True
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char('Device name', required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    adapter_code = fields.Selection([('simulation', 'Simulated device'), ('hik', 'Hikvision national-standard task'), ('json', 'Standard JSON gateway')], required=True, default='simulation')
    endpoint = fields.Char('Task dispatch URL', groups='base.group_system')
    api_key = fields.Char('App Key / Bearer Token', groups='base.group_system', copy=False)
    api_secret = fields.Char('Hikvision App Secret', groups='base.group_system', copy=False)
    callback_token = fields.Char('Callback credentials', groups='base.group_system', copy=False)
    supports_loose_goods = fields.Boolean('JSON gateway supports goods without containers',
        help='Enable only after confirming that the standard JSON gateway supports goods-line transport on site. Simulated devices always support it; Hikvision still requires carriers.')
    supports_location_scope = fields.Boolean('JSON gateway supports zone-to-location mapping')
    supports_repeated_goods = fields.Boolean('Real device supports multiple tasks using the same data', help='Enable after confirming on site that the device program supports repeated processing of the same goods data. Stock is not posted again.')
    task_type = fields.Char('Device task template', default='TRANSFER', required=True)
    category_id = fields.Many2one('wcs.equipment.category', 'Device categories', check_company=True)
    owner_user_id = fields.Many2one('res.users', 'Owner')
    technician_user_id = fields.Many2one('res.users', 'Technician')
    maintenance_team_id = fields.Many2one('wcs.team', 'Operation teams', check_company=True)
    partner_id = fields.Many2one('res.partner', 'Vendor', check_company=True)
    partner_ref = fields.Char('Vendor reference')
    location = fields.Char('Usage location')
    model = fields.Char('Model')
    serial_no = fields.Char('Serial number', copy=False)
    assign_date = fields.Date('Assignment date')
    effective_date = fields.Date('Actual date', default=fields.Date.context_today)
    warranty_date = fields.Date('Warranty expiration date')
    cost = fields.Float('Cost')
    note = fields.Html('Notes')
    color = fields.Integer('Color')
    task_tmpl = fields.Char('Task template', related='task_type', readonly=False)
    request_ids = fields.One2many('wcs.request', 'equipment_id', 'WCS operations')
    maintenance_count = fields.Integer('Operation statistics', compute='_compute_counts')

    @api.depends('request_ids')
    def _compute_counts(self):
        for device in self:
            device.maintenance_count = len(device.request_ids)

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [dict(vals, adapter_code=self.env['wcs.equipment.category'].browse(vals['category_id']).adapter_code)
                     if vals.get('category_id') else vals for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('category_id'):
            vals = dict(vals, adapter_code=self.env['wcs.equipment.category'].browse(vals['category_id']).adapter_code)
        return super().write(vals)

    def action_to_wcs_requests(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': self.env._('WCS operations'), 'res_model': 'wcs.request',
                'view_mode': 'kanban,list,form', 'domain': [('equipment_id', '=', self.id)]}


    @api.constrains('endpoint', 'adapter_code', 'api_key', 'api_secret')
    def _check_connection(self):
        for device in self:
            if device.endpoint:
                url = urlsplit(device.endpoint)
                if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password or url.query or url.fragment:
                    raise ValidationError(self.env._('Use an HTTP(S) endpoint without credentials or query parameters.'))
            if device.adapter_code == 'hik' and bool(device.api_key) != bool(device.api_secret):
                raise ValidationError(self.env._('Configure both HIK App Key and App Secret.'))

    def _connection_snapshot(self):
        self.ensure_one()
        # Only the private scheduler needs connection secrets; no RPC returns them.
        device = self.sudo()
        result = {key: device[key] for key in ('adapter_code', 'endpoint', 'api_key', 'api_secret')}
        if device.category_id:
            category = device.category_id
            result.update(adapter_code=category.adapter_code,
                          endpoint=(category.ip_post or '').rstrip('/') + (category.submit_path or '') if category.ip_post else device.endpoint,
                          api_key=category.app_key or device.api_key, api_secret=category.app_secret or device.api_secret)
        return result

    def _supports_wcs_loose_goods(self):
        self.ensure_one()
        return self.adapter_code == 'simulation' or (self.adapter_code == 'json' and self.supports_loose_goods)

    def _supports_wcs_location_scope(self):
        self.ensure_one()
        return self.adapter_code in ('simulation', 'hik') or (self.adapter_code == 'json' and self.supports_location_scope)
