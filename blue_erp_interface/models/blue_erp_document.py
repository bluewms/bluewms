from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .guard import ERP_TOKEN, internal


class BlueErpDocument(models.Model):
    _name = 'blue.erp.document'
    _description = 'ERP source documents'
    _check_company_auto = True
    _rec_name = 'number'

    interface_id = fields.Many2one('blue.erp.interface', required=True, check_company=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', required=True, index=True)
    external_id = fields.Char('ERP document ID', required=True, index=True)
    number = fields.Char('ERP document number', required=True)
    normalized = fields.Json('Normalized source document', required=True)
    content_hash = fields.Char(required=True)
    release_id = fields.Many2one('blue.config.release', 'Pinned code version', required=True, check_company=True, ondelete='restrict')
    picking_ids = fields.One2many('stock.picking', 'blue_erp_document_id', 'WMS document')
    event_ids = fields.One2many('blue.erp.event', 'document_id', 'Completion feedback')
    _unique_source = models.Constraint('UNIQUE(interface_id, external_id)', 'The ERP source document already exists.')

    @api.model_create_multi
    def create(self, vals_list):
        internal(self)
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(self.env._('Source documents and pinned versions cannot be modified.'))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_history(self):
        raise AccessError(self.env._('ERP source documents must be retained for traceability.'))

    def _location(self, root, code):
        if not code:
            return root
        records = self.env['stock.location'].search([
            ('barcode', '=', code), ('id', 'child_of', root.id), ('active', '=', True),
            ('company_id', 'in', [False, self.company_id.id])], limit=2)
        if len(records) != 1:
            raise ValidationError(self.env._("Location code is unknown, duplicated or outside the interface's allowed scope: %s", code))
        return records

    def _create_pickings(self):
        self.ensure_one()
        internal(self)
        interface = self.interface_id
        data = self.normalized
        partner = self.env['res.partner']
        if data['partner_code']:
            partner = partner.search([('ref', '=', data['partner_code']), ('company_id', 'in', [False, self.company_id.id])], limit=2)
            if len(partner) != 1:
                raise ValidationError(self.env._('The partner code does not exist or is not unique.'))
        groups = {}
        for row in data['lines']:
            product = self.env['product.product'].search([('default_code', '=', row['product_code']),
                ('is_storable', '=', True), ('company_id', 'in', [False, self.company_id.id])], limit=2)
            if len(product) != 1 or row['uom'] != product.uom_id.with_context(lang=None).name:
                raise ValidationError(self.env._('The product is missing, not unique or has a unit different from its stock unit: %s', row['product_code']))
            lot = self.env['stock.lot']
            if row['lot']:
                lot = lot.search([('name', '=', row['lot']), ('product_id', '=', product.id),
                                  ('company_id', '=', self.company_id.id)], limit=2)
                if len(lot) != 1:
                    raise ValidationError(self.env._('The lot does not exist or is not unique.'))
            source = self._location(interface.location_src_id, row['source_code'])
            destination = self._location(interface.location_dest_id, row['destination_code'])
            key = (row['group'], source.id, destination.id)
            if key not in groups:
                groups[key] = self.env['stock.picking'].with_context(blue_erp_token=ERP_TOKEN).create({
                    'company_id': self.company_id.id, 'picking_type_id': interface.picking_type_id.id,
                    'partner_id': partner.id, 'location_id': source.id, 'location_dest_id': destination.id,
                    'origin': self.number, 'blue_erp_document_id': self.id})
            move = self.env['stock.move'].with_context(blue_erp_token=ERP_TOKEN).create({
                'company_id': self.company_id.id, 'picking_id': groups[key].id,
                'product_id': product.id, 'uom_id': product.uom_id.id, 'product_uom_qty': row['quantity'],
                'location_id': source.id, 'location_dest_id': destination.id,
                'blue_erp_line_id': row['external_line_id']})
            if lot:
                move.blue_erp_lot_id = lot
        pickings = self.picking_ids
        pickings.action_confirm()
        # Native reservation and putaway retain the authoritative stock rules.
        pickings.action_assign()
