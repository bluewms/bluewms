from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..guard import TASK_NAME, TEAM_NAME


class BlueAIConnection(models.Model):
    _name = 'blue.ai.connection'
    _description = 'BlueWMS AI user connection'
    _rec_name = 'user_id'

    user_id = fields.Many2one('res.users', string='Odoo user', required=True,
                             default=lambda self: self.env.user, ondelete='cascade', index=True)
    active = fields.Boolean(default=True)
    agent_name = fields.Char('Cloud agent name', help='Use the exact cloud agent name, not the agent ID.')
    api_key = fields.Char('Business user API key', groups='base.group_system', copy=False)
    team_name = fields.Char('Fixed team', compute='_compute_fixed_names')
    task_name = fields.Char('General chat task', compute='_compute_fixed_names')

    _unique_user = models.Constraint('unique(user_id)', 'Each Odoo user can have only one cloud connection.')

    def _compute_fixed_names(self):
        for record in self:
            record.team_name = TEAM_NAME
            record.task_name = TASK_NAME

    @api.constrains('agent_name', 'api_key', 'user_id')
    def _check_binding(self):
        for record in self:
            if record.user_id.share:
                raise ValidationError(self.env._('Cloud connections can only be configured for internal users.'))
            if record.agent_name and (record.agent_name != record.agent_name.strip()
                                      or len(record.agent_name) > 128 or '\n' in record.agent_name):
                raise ValidationError(self.env._('The agent name must be a single line of up to 128 characters, without leading or trailing spaces.'))
            if record.api_key and (len(record.api_key) > 512 or any(c.isspace() for c in record.api_key)):
                raise ValidationError(self.env._('Invalid API key format.'))

    @api.model
    def _for_current_user(self):
        connection = self.search([
            ('user_id', '=', self.env.uid), ('active', '=', True), ('user_id.active', '=', True),
        ], limit=1)
        if not connection:
            raise UserError(self.env._('Ask an administrator to configure a cloud agent and business user key for the current Odoo user.'))
        return connection

    def action_test_connection(self):
        self.ensure_one()
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(self.env._('Only administrators can test or configure user connections.'))
        self.check_access('read')
        # Administrator deliberately tests this user's credential and scope.
        provider = self.env.ref('blue_ai_client.provider_blue_cloud').with_user(self.user_id)
        provider._get_client().test_connection()
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': self.env._('Connection successful'),
            'message': self.env._('The fixed team, selected agent and general task were configured successfully, and a model response was received.'),
            'type': 'success',
        }}
