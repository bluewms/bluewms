import hashlib
import json

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.blue_wcs_base.models.guard import WCS_TOKEN

from ..tools.protocol import CONTRACT
from .guard import PROTOCOL_TOKEN


class WcsRequest(models.Model):
    _inherit = 'wcs.request'

    protocol_release_id = fields.Many2one('blue.config.release', 'Pinned device protocol version', readonly=True,
                                          copy=False, check_company=True, ondelete='restrict')
    protocol_category_id = fields.Many2one('wcs.equipment.category', 'Pinned protocol category', readonly=True,
                                           copy=False, check_company=True, ondelete='restrict')
    protocol_task_snapshot = fields.Json('Pinned device payload input', readonly=True, copy=False)
    protocol_planned_location_id = fields.Many2one('stock.location', 'Original planned destination', readonly=True, check_company=True)
    protocol_actual_location_id = fields.Many2one('stock.location', 'Actual completion location', readonly=True, check_company=True)
    protocol_reported_point = fields.Char('Reported device point', readonly=True)
    protocol_subposition = fields.Char('Update package sublocation', readonly=True)
    protocol_last_callback = fields.Json('Raw completion callback', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('blue_wcs_token') is not WCS_TOKEN:
            return super().create(vals_list)
        prepared = []
        for vals in vals_list:
            vals = dict(vals)
            device = self.env['wcs.equipment'].browse(vals['equipment_id'])
            if device.adapter_code == 'protocol':
                category = device.category_id
                release = category._protocol_release()
                vals.update(protocol_release_id=release.id, protocol_category_id=category.id,
                            protocol_planned_location_id=vals.get('location_dest_id'))
            prepared.append(vals)
        tasks = super().create(prepared)
        for task in tasks.filtered('protocol_release_id'):
            task.with_context(blue_protocol_token=PROTOCOL_TOKEN).write({
                'protocol_task_snapshot': task._protocol_input(frozen=False)})
        return tasks

    def _wcs_workflow_fields(self):
        allowed = super()._wcs_workflow_fields()
        if self.env.context.get('blue_protocol_token') is PROTOCOL_TOKEN:
            allowed |= {'protocol_task_snapshot', 'protocol_actual_location_id', 'protocol_reported_point',
                        'protocol_subposition', 'protocol_last_callback', 'location_dest_id'}
        return allowed

    def _requires_callback_auth(self):
        if self.protocol_release_id:
            return bool(self.protocol_category_id.sudo().callback_token)
        return super()._requires_callback_auth()

    def _protocol_scope(self):
        self.ensure_one()
        return json.loads(self.protocol_release_id.snapshot)['scope']['device_scope']

    def _protocol_input(self, phase='request', message=None, http_status=0, frozen=True):
        self.ensure_one()
        if frozen and self.protocol_task_snapshot:
            data = json.loads(json.dumps(self.protocol_task_snapshot))
            data['request'].update(phase=phase, message=message or {}, http_status=http_status)
            return data
        items = [{'product_code': row.product_id.default_code or str(row.product_id.id),
                  'quantity': row.quantity, 'uom': row.uom_id.name, 'lot': row.lot_id.name or ''}
                 for row in self.plan_id.line_ids] if self.role == 'goods' else []
        return {'request': {'phase': phase, 'task': {'task_id': self.name, 'source': self.source_point,
            'destination': self.destination_point, 'template': self.task_type, 'carrier': self.carrier_code or '',
            'device_code': self.equipment_id.protocol_device_code or '', 'role': self.role,
            'operation': self.picking_type_id.code},
            'parameters': self._protocol_scope()['parameters'],
            'message': message or {}, 'http_status': http_status}, 'candidates': items}

    def _protocol_run(self, phase, message=None, http_status=0):
        self.ensure_one()
        return self.env['blue.extension.contract']._run(self.protocol_release_id.version_id.code_text,
            self._protocol_input(phase, message, http_status), CONTRACT)

    def _payload(self):
        return self._protocol_run('request')['body'] if self.protocol_release_id else super()._payload()

    def _preflight(self):
        if self.protocol_release_id:
            if self.protocol_category_id != self.equipment_id.category_id or self.equipment_id.adapter_code != 'protocol':
                raise UserError(self.env._('The device category or protocol has changed. Review the pinned tasks first.'))
            self.protocol_category_id._protocol_check_configuration()
            if not self.protocol_category_id._protocol_scope_matches(self._protocol_scope()):
                raise UserError(self.env._('The manual interface configuration has changed. Review the pinned tasks first.'))
        return super()._preflight()

    def _dispatch_connection(self):
        data = super()._dispatch_connection()
        if self.protocol_release_id:
            data.update(protocol_headers=self._protocol_run('request').get('headers', {}),
                        protocol_code=self.protocol_release_id.version_id.code_text,
                        protocol_input=self._protocol_input())
        return data

    def _receive_event(self, event_id, event, point='', actual_destination=''):
        if self.protocol_release_id and self.env.context.get('blue_protocol_token') is not PROTOCOL_TOKEN:
            raise UserError(self.env._('This task must complete through its pinned device protocol callback, not a generic device receipt.'))
        return super()._receive_event(event_id, event, point, actual_destination)

    def _protocol_location(self, code):
        scope = self._protocol_scope()
        if scope.get('interface_mode') == 'http_json':
            warehouse = self.picking_type_id.warehouse_id
            if not warehouse or warehouse.company_id != self.company_id:
                raise ValidationError(self.env._('The operation warehouse cannot be determined. The stock destination cannot be updated.'))
            root_id = warehouse.view_location_id.id
        else:
            root_id = scope['destination_root_id']
            if not scope['allow_destination'] or not root_id:
                raise ValidationError(self.env._('The historical protocol does not allow stock destination updates.'))
        base = fields.Domain('company_id', '=', self.company_id.id) & fields.Domain('usage', '=', 'internal')
        base &= fields.Domain('id', 'child_of', root_id)
        base &= fields.Domain('barcode', '=', code) | fields.Domain('agv_map_point', '=', code)
        locations = self.env['stock.location'].search(base, limit=2)
        if len(locations) != 1:
            raise ValidationError(self.env._('The completion location code must uniquely match an existing location in the approved zone.'))
        location = locations
        if location._blue_stock_blocking_location(receiving=True):
            raise ValidationError(self.env._('The actual destination is frozen or blocks inbound stock.'))
        return location

    def _protocol_check_final_goods(self):
        if self.role != 'goods' or not self.plan_id.line_ids:
            raise ValidationError(self.env._('Location updates must reference a specific goods line.'))
        if self.search_count([('plan_id', '=', self.plan_id.id), ('role', '=', 'goods'),
                              ('step', '>', self.step), ('state', '!=', 'cancelled')], limit=1):
            raise ValidationError(self.env._('Intermediate transport steps cannot update the final stock location or package sublocation.'))
        if self.picking_id.state in ('done', 'cancel'):
            raise ValidationError(self.env._('Historical locations cannot be updated on completed or cancelled stock documents.'))

    def _protocol_apply_location(self, location):
        self._protocol_check_final_goods()
        if location != self.protocol_planned_location_id and self.search_count([
                ('plan_id', '=', self.plan_id.id), ('step', '>', self.step),
                ('state', '!=', 'cancelled')], limit=1):
            raise ValidationError(self.env._('This plan has subsequent pinned device programs. Review the new destination and subsequent route before reassignment.'))
        rows = self.plan_id.line_ids
        lines = rows.move_line_id
        if len(lines) != len(rows) or any(line.state in ('done', 'cancel') for line in lines):
            raise ValidationError(self.env._('The stock line has changed. Review the actual completion location.'))
        if self.env['wcs.plan.line'].search_count([
                ('move_line_id', 'in', lines.ids), ('plan_id', '!=', self.plan_id.id),
                ('plan_id.request_ids.state', '!=', 'cancelled')], limit=1):
            raise ValidationError(self.env._('This stock line has multiple transport plans. Review the actual location manually.'))
        for row in rows:
            line = row.move_line_id
            if (line.product_id != row.product_id or line.lot_id != row.lot_id or line.uom_id != row.uom_id
                    or line.uom_id.compare(line.quantity, row.quantity) != 0):
                raise ValidationError(self.env._('The quantity is partial or the goods have changed. The entire stock line cannot be moved to the reported location.'))
            if line.location_id == location:
                raise ValidationError(self.env._('The actual destination cannot be the original stock source.'))
        # Serialize capacity and package-slot decisions for this exact approved location.
        self.env.cr.execute('SELECT id FROM stock_location WHERE id = %s FOR UPDATE', [location.id])
        location.invalidate_recordset()
        products = rows.product_id
        check = location.with_context(exclude_sml_ids=set(lines.ids), products=products)
        carrier = self.plan_id.carrier_id
        if carrier and carrier.package_type_id:
            packages = self.env['stock.quant'].search([
                ('location_id', '=', location.id), ('quantity', '>', 0)]).package_id.outermost_package_id
            pending = self.env['stock.move.line'].search([
                ('location_dest_id', '=', location.id), ('state', 'not in', ['done', 'cancel']),
                ('id', 'not in', lines.ids)]).result_package_id.outermost_package_id
            count = len((packages | pending).filtered(lambda item: item != carrier and item.package_type_id == carrier.package_type_id))
            if not check._check_can_be_used(products, package=carrier, location_qty=count):
                raise ValidationError(self.env._('The actual destination does not meet native package capacity, weight or mixing conditions.'))
        else:
            for product in products:
                quantity = sum(row.uom_id._compute_quantity(row.quantity, product.uom_id, round=False)
                               for row in rows if row.product_id == product)
                existing = self.env['stock.quant'].search([
                    ('location_id', '=', location.id), ('product_id', '=', product.id)]).mapped('quantity')
                incoming = self.env['stock.move.line'].search([
                    ('location_dest_id', '=', location.id), ('product_id', '=', product.id),
                    ('state', 'not in', ['done', 'cancel']), ('id', 'not in', lines.ids)])
                forecast = sum(existing) + sum(incoming.mapped('quantity_product_uom'))
                if not check._check_can_be_used(product, quantity=quantity, location_qty=forecast):
                    raise ValidationError(self.env._('The actual destination does not meet native capacity, weight or mixing conditions.'))
        lines.with_context(blue_wcs_token=WCS_TOKEN).write({'location_dest_id': location.id})
        self.with_context(blue_wcs_token=WCS_TOKEN, blue_protocol_token=PROTOCOL_TOKEN).write({
            'location_dest_id': location.id, 'protocol_actual_location_id': location.id})

    def _protocol_packages(self):
        self.ensure_one()
        return self.plan_id.carrier_id or self.plan_id.line_ids.package_id

    def _protocol_write_subposition(self, value):
        locations = self.plan_id.line_ids.move_line_id.location_dest_id
        if len(locations) != 1:
            raise ValidationError(self.env._('A sublocation must belong to one unique actual stock location.'))
        location = locations
        # Coordinate occupancy also includes completed device events awaiting stock posting.
        self.env.cr.execute('SELECT id FROM stock_location WHERE id = %s FOR UPDATE', [location.id])
        location.invalidate_recordset()
        if location.coordinate_ids:
            coordinates = location.coordinate_ids.filtered(lambda item: value in (item.name, item.location_code))
            if len(coordinates) != 1:
                raise ValidationError(self.env._('The reported sublocation does not uniquely match a configured capacity position in this location.'))
            aliases = list({item for item in (coordinates.name, coordinates.location_code) if item})
            own = self._protocol_packages().outermost_package_id
            quants = self.env['stock.quant'].search(fields.Domain('location_id', '=', location.id)
                & (fields.Domain('quantity', '!=', 0) | fields.Domain('reserved_quantity', '!=', 0)))
            occupied = (quants.package_id.outermost_package_id - own).filtered(lambda item: item.package_removal_priority in aliases)
            pending = self.search_count([('id', '!=', self.id), ('company_id', '=', self.company_id.id),
                ('protocol_subposition', 'in', aliases), ('state', '=', 'completed'),
                ('picking_id.state', 'not in', ['done', 'cancel']),
                ('plan_id.line_ids.move_line_id.location_dest_id', '=', location.id)], limit=1)
            if occupied or pending:
                raise ValidationError(self.env._('The reported sublocation is occupied by another package or a pending posting task.'))
        self._protocol_packages().write({'package_removal_priority': value})

    def _protocol_receive(self, message):
        self.ensure_one()
        self._lock()
        result = self._protocol_run('callback', message)
        if self.equipment_id.protocol_device_code and message.get('deviceId') != self.equipment_id.protocol_device_code:
            raise ValidationError(self.env._('The callback device code does not match the task device.'))
        intent = {key: value for key, value in result.items() if key != 'response'}
        event_id = hashlib.sha256(json.dumps(intent, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        event = self.env['wcs.event'].search([('request_id', '=', self.id), ('external_id', '=', event_id)], limit=1)
        if event:
            return result['response']
        if self.state not in ('sending', 'accepted', 'running', 'unknown') or self.picking_id.state in ('done', 'cancel'):
            raise ValidationError(self.env._('This task is not accepting new completion reports.'))
        if self.equipment_id.category_id != self.protocol_category_id or not self.equipment_id.active:
            raise ValidationError(self.env._('The callback task device or category has changed.'))
        scope = self._protocol_scope()
        if result['destination_code']:
            self._protocol_apply_location(self._protocol_location(result['destination_code']))
        elif result['point'] and not result['subposition'] and result['point'] != self.destination_point:
            raise ValidationError(self.env._('The reported point differs from the planned destination. Define the sublocation or stock location mapping in the protocol.'))
        if result['subposition']:
            self._protocol_check_final_goods()
            if (scope.get('interface_mode') != 'http_json' and not scope['allow_subposition']) or not self._protocol_packages():
                raise ValidationError(self.env._('This task or category does not allow package sublocation updates.'))
            self._protocol_write_subposition(result['subposition'])
        controlled = self.with_context(blue_wcs_token=WCS_TOKEN, blue_protocol_token=PROTOCOL_TOKEN,
                                      blue_protocol_report=message)
        controlled.write({'protocol_reported_point': result['point'], 'protocol_subposition': result['subposition'],
                          'protocol_last_callback': message})
        controlled._receive_event(event_id, 'end', point=result['point'])
        return result['response']
