from odoo import models
from odoo.exceptions import UserError

from ..guard import BINDING_TOKEN, HOOK_TASKS


class BlueConfigProfile(models.Model):
    _inherit = 'blue.config.profile'

    def _blue_ai_contracts(self):
        return {'putaway_policy': ('putaway_policy/1', 'putaway_policy/2'), 'wcs_creation': ('wcs_creation/4',)}

    def action_blue_ai_chat(self):
        self._check_manager()
        if self.hook_code not in self._blue_ai_contracts():
            raise UserError(self.env._('This AI code entry supports putaway policies and WCS /4. Other entries require contract and business validation first.'))
        if self.hook_code == 'wcs_creation' and self.contract != 'wcs_creation/4':
            raise UserError(self.env._('Legacy WCS contracts and published versions are retained. For full AI orchestration, create, test and publish a /4 configuration. Existing assets are not converted automatically.'))
        if self.contract not in self._blue_ai_contracts()[self.hook_code]:
            raise UserError(self.env._('AI generation is not enabled for this business contract.'))
        provider = self.env.ref('blue_ai_client.provider_blue_cloud')
        if not provider.active or not provider._can_serve():
            raise UserError(self.env._("Enable BlueWMS Cloud and configure the current user's connection first."))
        provider = provider.with_context(blue_ai_task_name=HOOK_TASKS[self.hook_code],
                                         blue_ai_contract=self.contract,
                                         allowed_company_ids=[self.company_id.id])
        session = self.env['muk_ai.session'].with_context(blue_ai_binding_token=BINDING_TOKEN).create({
            'name': self.env._('AI edit: %s', self.name),
            'agent_id': self.env.ref('blue_ai_client.agent_blue_code').id,
            'view_context': {'kind': 'record', 'model': self._name, 'id': self.id, 'display_name': self.name},
            'blue_profile_id': self.id,
            'blue_draft_hash': self._draft_hash(),
            'blue_base_release_id': self.active_release_id.id,
            'blue_task_name': HOOK_TASKS[self.hook_code],
            'blue_hook_code': self.hook_code,
            'blue_contract': self.contract,
            'blue_company_id': self.company_id.id,
            'blue_identity_scope': provider._get_client().identity_scope(),
        })
        return {'type': 'ir.actions.client', 'tag': 'blue_ai_client.open_code_chat', 'name': session.name,
                'params': {'session_id': session.id}}
