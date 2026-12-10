import re
from urllib.parse import unquote, urlsplit

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .guard import manager


class BlueErpOperation(models.Model):
    _name = 'blue.erp.operation'
    _description = 'Allowed ERP external operations'
    _check_company_auto = True

    name = fields.Char('Operation name', required=True)
    interface_id = fields.Many2one('blue.erp.interface', required=True, ondelete='cascade', check_company=True)
    company_id = fields.Many2one(related='interface_id.company_id', store=True)
    code = fields.Char('Operation code', required=True)
    path = fields.Char('Request path', required=True)
    _unique_code = models.Constraint('UNIQUE(interface_id, code)', 'Operation codes must be unique within an interface.')

    @api.constrains('code', 'path')
    def _check_values(self):
        for operation in self:
            parts = urlsplit(operation.path or '')
            decoded = unquote(operation.path or '')
            if (not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', operation.code or '')
                    or not decoded.startswith('/') or decoded.startswith('//') or '\\' in decoded
                    or any(ord(c) < 32 for c in decoded) or parts.scheme or parts.netloc or parts.fragment
                    or '..' in decoded.split('/') or len(decoded) > 1024):
                raise ValidationError(self.env._('Operation codes must use lowercase letters and underscores. Paths must be relative to this service.'))

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.interface_id._lock_configuration()
        return records

    def write(self, vals):
        manager(self)
        if 'interface_id' in vals:
            raise UserError(self.env._('The interface of an operation cannot be changed.'))
        self.interface_id._lock_configuration()
        return super().write(vals)

    def unlink(self):
        manager(self)
        self.interface_id._lock_configuration()
        return super().unlink()
