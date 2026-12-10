import json

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .guard import ERP_TOKEN, internal, manager


class BlueErpDelivery(models.Model):
    _name = 'blue.erp.delivery'
    _description = 'ERP external operation records'
    _order = 'event_id desc, sequence'
    _check_company_auto = True

    event_id = fields.Many2one('blue.erp.event', required=True, check_company=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', required=True, index=True)
    sequence = fields.Integer('Step', required=True)
    operation = fields.Char('Operation code', required=True)
    path = fields.Char('Fixed request path', required=True)
    body = fields.Json('Exact dispatch payload', required=True)
    headers = fields.Json('Header credential reference', default=dict)
    state = fields.Selection([('pending', 'Pending dispatch'), ('sending', 'Dispatching'), ('failed', 'Confirmed failure'), ('unknown', 'Awaiting review'), ('done', 'Successful')],
                              required=True, default='pending')
    sent_at = fields.Datetime('Dispatched on')
    external_number = fields.Char('ERP response document number')
    result = fields.Char('Processing result')
    reconciliation_note = fields.Char('Manual review notes', copy=False)
    history = fields.Json('Operation history', default=list)
    _unique_step = models.Constraint('UNIQUE(event_id, sequence)', 'The same event step cannot be repeated.')

    @api.model_create_multi
    def create(self, vals_list):
        internal(self)
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) == {'reconciliation_note'}:
            manager(self)
        elif self.env.context.get('blue_erp_token') is ERP_TOKEN:
            if set(vals) - {'state', 'sent_at', 'external_number', 'result', 'history'}:
                raise AccessError(self.env._('External operation request snapshots cannot be modified.'))
        else:
            raise AccessError(self.env._('Use ERP review buttons to change dispatch status.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_history(self):
        raise AccessError(self.env._('External operation records must be retained.'))

    def _lock(self):
        self.ensure_one()
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM blue_erp_delivery WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset()

    def _connection(self):
        self.ensure_one()
        interface = self.event_id.interface_id
        scope = json.loads(self.event_id.release_id.snapshot)['scope']['erp_scope']
        if not interface.active or not interface.connection_id.active or scope != interface._scope():
            raise UserError(self.env._('The ERP connection or approved scope has changed.'))
        # Exact private credentials for this step's already authorized connection only.
        connection = interface.connection_id.sudo()
        return {'url': connection.base_url.rstrip('/') + self.path, 'app_key': connection.app_key or '',
                'app_secret': connection.app_secret or '', 'auth_mode': connection.auth_mode,
                'idempotency_key': self.event_id.event_key + ':' + str(self.sequence)}

    def _finish(self, state, external_number='', result=''):
        self.ensure_one()
        history = list(self.history or [])
        history.append({'state': state, 'at': fields.Datetime.to_string(fields.Datetime.now()),
                        'user_id': self.env.uid, 'note': result})
        self.with_context(blue_erp_token=ERP_TOKEN).write({'state': state, 'external_number': external_number,
            'result': result or {'done': 'ERP 已确认成功.', 'failed': 'ERP 明确拒绝,请核对.',
                                 'unknown': '结果不明确,请向 ERP 核对,勿盲目重发.'}[state], 'history': history[-100:]})
        self.event_id._refresh_state()

    def action_confirm_done(self):
        manager(self)
        for delivery in self:
            delivery._lock()
            if delivery.state != 'unknown' or not delivery.reconciliation_note:
                raise UserError(self.env._('Enter review notes confirming that ERP processed this operation awaiting review.'))
            delivery._finish('done', result=delivery.reconciliation_note)

    def action_confirm_not_sent(self):
        manager(self)
        for delivery in self:
            delivery._lock()
            if delivery.state not in ('unknown', 'failed') or not delivery.reconciliation_note:
                raise UserError(self.env._('Confirm ERP has not processed the request, enter review notes, then requeue.'))
            history = list(delivery.history or [])
            history.append({'state': 'pending', 'at': fields.Datetime.to_string(fields.Datetime.now()),
                            'user_id': self.env.uid, 'note': delivery.reconciliation_note})
            delivery.with_context(blue_erp_token=ERP_TOKEN).write({'state': 'pending', 'result': '人工确认 ERP 未处理后重新排队.',
                                                                  'history': history[-100:]})
            delivery.event_id._refresh_state()
