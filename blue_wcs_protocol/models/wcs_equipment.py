from odoo import fields, models
from odoo.exceptions import UserError


class WcsEquipment(models.Model):
    _inherit = 'wcs.equipment'

    adapter_code = fields.Selection(selection_add=[('protocol', 'Editable HTTP interface')], ondelete={'protocol': 'set default'})
    protocol_device_code = fields.Char('Vendor device code', help='A callback deviceId is used for verification, not as a connection address or credential.')

    def _supports_wcs_loose_goods(self):
        return self.supports_loose_goods if self.adapter_code == 'protocol' else super()._supports_wcs_loose_goods()

    def _supports_wcs_location_scope(self):
        return self.supports_location_scope if self.adapter_code == 'protocol' else super()._supports_wcs_location_scope()

    def write(self, vals):
        self.check_access('write')
        if {'category_id', 'adapter_code', 'company_id', 'protocol_device_code', 'active'}.intersection(vals):
            if self.env['wcs.request'].sudo().search([
                    ('equipment_id', 'in', self.ids), ('protocol_release_id', '!=', False),
                    ('state', 'not in', ['completed', 'cancelled'])], limit=1):
                raise UserError(self.env._('This device has pending protocol tasks. Its category and code cannot change, and it cannot be deactivated.'))
        return super().write(vals)

    def _connection_snapshot(self):
        if self.adapter_code != 'protocol':
            return super()._connection_snapshot()
        self.ensure_one()
        # Private sender only; new protocols never fall back to historical device credentials.
        category = self.category_id.sudo()
        if not category or category.adapter_code != 'protocol':
            raise UserError(self.env._('Editable interfaces must reference a device category in the same company.'))
        return {'adapter_code': 'protocol', 'endpoint': (category.ip_post or '').rstrip('/') + (category.submit_path or ''),
                'api_key': category.app_key or '', 'api_secret': category.app_secret or '',
                'auth_mode': ('headers' if category.protocol_auth_mode == 'headers' and category.app_key
                              else 'bearer' if category.app_key else 'none'), 'key_header': category.protocol_key_header,
                'secret_header': category.protocol_secret_header}
