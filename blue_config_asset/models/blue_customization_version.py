from odoo import api, fields, models
from odoo.exceptions import AccessError

from .asset_guard import check_internal


class BlueCustomizationVersion(models.Model):
    _name = 'blue.customization.version'
    _description = 'Immutable validated Blue policy version'
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char('Version name', required=True)
    profile_id = fields.Many2one('blue.config.profile', required=True, ondelete='restrict', check_company=True, index=True)
    company_id = fields.Many2one('res.company', required=True, ondelete='restrict', index=True)
    template_id = fields.Many2one('blue.scene.template', required=True, ondelete='restrict')
    contract = fields.Char('Interface version', required=True)
    code_text = fields.Text('Exact code', required=True)
    requirements = fields.Text('Requirements description')
    test_cases = fields.Text('Test input', required=True)
    test_result = fields.Text('Validation result', required=True)
    content_hash = fields.Char('Content checksum', required=True)
    source = fields.Selection([('manual', 'Edit manually'), ('example', 'Standard example'), ('ai', 'Generate with AI')], required=True)
    conversation_ref = fields.Char('AI session reference')
    knowledge_references = fields.Text('Cloud reference version')
    base_release_id = fields.Many2one('blue.config.release', ondelete='restrict', check_company=True)

    @api.model_create_multi
    def create(self, vals_list):
        check_internal(self)
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(self.env._('Validated versions are immutable. Create a new draft.'))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_immutable(self):
        raise AccessError(self.env._('Validated versions must be retained for audit and rollback.'))
