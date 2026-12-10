from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    _inherit = 'res.company'

    blue_barcode_profile_id = fields.Many2one('blue.config.profile', 'General barcode parsing configuration', ondelete='restrict')

    @api.constrains('blue_barcode_profile_id')
    def _check_barcode_profile(self):
        for company in self:
            profile = company.blue_barcode_profile_id
            if profile and (profile.hook_code != 'barcode_policy' or profile.company_id != company):
                raise ValidationError(self.env._('The general barcode configuration must be a barcode policy asset in the same company.'))
