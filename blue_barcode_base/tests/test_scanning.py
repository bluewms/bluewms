from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.addons.base.tests.common import BaseCommon


@tagged('post_install', '-at_install')
class TestBarcodeScanning(BaseCommon):
    _test_user_groups = ('stock.group_stock_manager', 'base.group_system')

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env['stock.warehouse'].create({'name': 'Scan warehouse', 'code': 'SCAN'})
        cls.product = cls.env['product.product'].create({'name': 'Scan product', 'is_storable': True, 'barcode': '000SCAN1'})
        cls.client = 'client_barcode_000001'
        cls.service = cls.env['blue.barcode.service']

    def _picking(self, quantity=10, source=None, destination=None):
        picking = self.env['stock.picking'].create({'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': (source or self.warehouse.in_type_id.default_location_src_id).id,
            'location_dest_id': (destination or self.warehouse.lot_stock_id).id})
        self.env['stock.move'].create({'picking_id': picking.id,
            'product_id': self.product.id, 'product_uom_qty': quantity, 'uom_id': self.product.uom_id.id,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id})
        picking.action_confirm()
        return picking

    def _session(self, picking=None):
        picking = picking or self._picking()
        view = self.service.open_session('picking', picking.id, self.client)
        return self.env['blue.barcode.session'].browse(view['id'])

    def _scan(self, session, event='barcode_event_000001', payload=None, revision=None):
        return session.action_event(self.client, event, session.revision if revision is None else revision,
                                    payload or {'raw': self.product.barcode})

    def test_two_real_scans_add_twice_but_retry_once(self):
        session = self._session()
        result = self._scan(session)
        self.assertEqual(result['event']['quantity'], 1)
        replay = self._scan(session, revision=0)
        self.assertTrue(replay['replayed'])
        self.assertEqual(session.picking_id.move_line_ids.quantity, 1)
        self._scan(session, event='barcode_event_000002')
        self.assertEqual(session.picking_id.move_line_ids.quantity, 2)
        self.assertEqual(len(session.event_ids), 2)

    def test_delayed_retry_returns_original_event_with_current_view(self):
        session = self._session()
        first = self._scan(session)
        second = self._scan(session, event='barcode_event_000002')

        replay = self._scan(session, revision=0)

        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['event'], first['event'])
        self.assertEqual(replay['view']['revision'], second['view']['revision'])
        self.assertEqual(session.picking_id.move_line_ids.quantity, 2)
        self.assertEqual(len(session.event_ids), 2)

    def test_out_of_order_new_scan_can_retry_after_refresh_without_double_counting(self):
        session = self._session()
        self._scan(session)
        event = 'barcode_event_000002'
        current_revision = session.revision

        with self.assertRaises(UserError):
            self._scan(session, event=event, revision=0)

        self.assertFalse(session.event_status(self.client, event)['found'])
        self.assertEqual(session.revision, current_revision)
        self.assertEqual(session.picking_id.move_line_ids.quantity, 1)
        result = self._scan(session, event=event, revision=current_revision)
        self.assertFalse(result['replayed'])
        self.assertEqual(session.picking_id.move_line_ids.quantity, 2)
        self.assertEqual(len(session.event_ids), 2)

    def test_reused_id_with_different_payload_rejected(self):
        session = self._session()
        self._scan(session)
        with self.assertRaises(ValidationError):
            self._scan(session, payload={'raw': 'DIFFERENT'})
        self.assertEqual(session.picking_id.move_line_ids.quantity, 1)

    def test_reservation_is_not_already_scanned(self):
        picking = self._picking()
        values = {'move_id': picking.move_ids.id, 'picking_id': picking.id,
            'product_id': self.product.id, 'uom_id': self.product.uom_id.id,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id,
            'quantity': 10, 'picked': False}
        if picking.move_line_ids:
            picking.move_line_ids.write({'quantity': 10, 'picked': False})
        else:
            self.env['stock.move.line'].create(values)
        session = self._session(picking)
        self.assertEqual(session._rows()[0]['quantity'], 0)
        self._scan(session)
        self.assertEqual(picking.move_line_ids.quantity, 1)
        self.assertTrue(picking.move_line_ids.picked)

    def test_overquantity_and_negative_total_rejected(self):
        session = self._session(self._picking(1))
        self._scan(session)
        with self.assertRaises(UserError):
            self._scan(session, event='barcode_event_000002')
        with self.assertRaises(ValidationError):
            self._scan(session, event='barcode_event_000003', payload={'row_key': session._rows()[0]['key'], 'total': -1})
        self.assertEqual(session.picking_id.move_line_ids.quantity, 1)

    def test_manual_total_then_increment(self):
        session = self._session()
        row = session._rows()[0]
        self._scan(session, payload={'row_key': row['key'], 'total': 8})
        self._scan(session, event='barcode_event_000002')
        self.assertEqual(session.picking_id.move_line_ids.quantity, 9)

    def test_terminal_browse_filters_operation_type_and_reports_visible_work(self):
        receipt = self._picking()
        operation = next(item for item in self.service.operation_types()
            if item['id'] == receipt.picking_type_id.id)
        self.assertGreaterEqual(operation['count'], 1)
        records = self.service.list_records('operations', operation_type_id=receipt.picking_type_id.id)
        item = next(item for item in records['items'] if item['id'] == receipt.id)
        self.assertEqual(item['kind'], 'picking')
        self.assertTrue(item['state'])
        other = self.service.list_records('operations', operation_type_id=self.warehouse.out_type_id.id)
        self.assertNotIn(receipt.id, [item['id'] for item in other['items']])
        with self.assertRaises(ValidationError):
            self.service.list_records('operations', operation_type_id=True)

    def test_scan_unique_location_returns_its_terminal_page_without_counting(self):
        picking = self._picking()
        destination = picking.location_dest_id
        destination.barcode = 'TERMINAL-DESTINATION'
        session = self._session(picking)
        row = session._rows()[0]
        response = self._scan(session, payload={'raw': destination.barcode})
        self.assertEqual(response['event']['group'], row['group'])
        self.assertEqual(session._rows()[0]['quantity'], 0)

    def _destination_child(self, parent=None, **values):
        return self.env['stock.location'].create({
            'name': 'Scan child', 'location_id': (parent or self.warehouse.lot_stock_id).id,
            'company_id': self.env.company.id, 'barcode': 'SCAN-CHILD', **values})

    def test_scanned_child_destination_updates_only_selected_line_without_counting_again(self):
        destination = self._destination_child()
        session = self._session()
        self._scan(session)
        row = session._rows()[0]
        payload = {'raw': destination.barcode, 'row_key': row['key'], 'group': row['group']}
        result = self._scan(session, event='barcode_event_child001', payload=payload)
        self.assertEqual(session.picking_id.move_line_ids.location_dest_id, destination)
        self.assertEqual(session.picking_id.move_line_ids.quantity, 1)
        self.assertEqual(session.picking_id.move_ids.location_dest_id, self.warehouse.lot_stock_id)
        self.assertEqual(result['event']['key'], row['key'])
        self.assertEqual(result['event']['group'], session._rows()[0]['group'])
        replay = self._scan(session, event='barcode_event_child001', payload=payload, revision=1)
        self.assertTrue(replay['replayed'])
        self.assertEqual(session.picking_id.move_line_ids.quantity, 1)
        self._scan(session, event='barcode_event_child002')
        self.assertEqual(session.picking_id.move_line_ids.quantity, 2)
        self.assertEqual(session.picking_id.move_line_ids.location_dest_id, destination)

    def test_child_destination_requires_counted_unique_row(self):
        destination = self._destination_child()
        session = self._session()
        self.assertEqual(session._decode(destination.barcode)['kind'], 'location')
        with self.assertRaisesRegex(UserError, 'Scan and select a unique'):
            self._scan(session, payload={'raw': destination.barcode})
        self.assertFalse(session.picking_id.move_line_ids.filtered('picked'))

    def test_registered_location_outside_move_destination_is_not_treated_as_product(self):
        outside = self._destination_child(parent=self.warehouse.view_location_id)
        session = self._session()
        self._scan(session)
        row = session._rows()[0]
        self.assertEqual(session._decode(outside.barcode)['kind'], 'location')
        with self.assertRaisesRegex(UserError, 'original destination scope'):
            self._scan(session, event='barcode_event_child001',
                       payload={'raw': outside.barcode, 'row_key': row['key'], 'group': row['group']})
        self.assertEqual(session.picking_id.move_line_ids.location_dest_id, self.warehouse.lot_stock_id)
        self.assertEqual(session.picking_id.move_line_ids.quantity, 1)

    def test_child_destination_respects_parent_freeze_and_storage_capacity(self):
        destination = self._destination_child()
        session = self._session()
        self._scan(session)
        row = session._rows()[0]
        payload = {'raw': destination.barcode, 'row_key': row['key'], 'group': row['group']}
        self.warehouse.lot_stock_id.is_locking = True
        with self.assertRaisesRegex(UserError, 'frozen|blocks inbound'):
            self._scan(session, event='barcode_event_child001', payload=payload)
        self.warehouse.lot_stock_id.is_locking = False
        category = self.env['stock.storage.category'].create({'name': 'Full child', 'max_weight': 0.5})
        self.product.weight = 1
        destination.storage_category_id = category
        with self.assertRaisesRegex(UserError, 'capacity'):
            self._scan(session, event='barcode_event_child002', payload=payload)
        self.assertEqual(session.picking_id.move_line_ids.location_dest_id, self.warehouse.lot_stock_id)
        self.assertEqual(session.picking_id.move_line_ids.quantity, 1)

    def test_child_destination_never_rewrites_other_product_lines(self):
        destination = self._destination_child()
        picking = self._picking()
        other = self.env['product.product'].create({
            'name': 'Other scan product', 'is_storable': True, 'barcode': 'OTHER-SCAN-PRODUCT'})
        move = self.env['stock.move'].create({
            'picking_id': picking.id, 'product_id': other.id, 'product_uom_qty': 10,
            'uom_id': other.uom_id.id, 'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id})
        move._action_confirm()
        session = self._session(picking)
        self._scan(session)
        self._scan(session, event='barcode_event_other001', payload={'raw': other.barcode})
        with self.assertRaisesRegex(UserError, 'unique'):
            self._scan(session, event='barcode_event_child001', payload={'raw': destination.barcode})
        row = next(r for r in session._rows() if r['product_id'] == self.product.id)
        self._scan(session, event='barcode_event_child002', payload={
            'raw': destination.barcode, 'row_key': row['key'], 'group': row['group']})
        self.assertEqual(move.move_line_ids.location_dest_id, self.warehouse.lot_stock_id)
        self.assertEqual(move.move_line_ids.quantity, 1)
        self.assertEqual(picking.move_line_ids.filtered(lambda l: l.product_id == self.product).location_dest_id, destination)

    def test_child_destination_does_not_lock_following_scans(self):
        destination = self._destination_child()
        picking = self._picking()
        other = self.env['product.product'].create({
            'name': 'Unlocked scan product', 'is_storable': True, 'barcode': 'UNLOCKED-SCAN-PRODUCT'})
        self.env['stock.move'].create({
            'picking_id': picking.id, 'product_id': other.id, 'product_uom_qty': 10,
            'uom_id': other.uom_id.id, 'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id})._action_confirm()
        session = self._session(picking)
        page = session._rows()[0]['group']
        self._scan(session, payload={'raw': self.product.barcode, 'group': page})
        row = next(r for r in session._rows() if r['product_id'] == self.product.id)
        moved = self._scan(session, event='barcode_event_child001', payload={
            'raw': destination.barcode, 'row_key': row['key'], 'group': page})
        # 原页还有未完成的商品, 留在原页; 换位的那一行去了新页.
        self.assertEqual(moved['event']['group'], page)
        self.assertNotEqual(moved['event']['moved_group'], page)
        self.assertNotIn('destination_id', session.scan_context or {})
        self._scan(session, event='barcode_event_other001', payload={'raw': other.barcode, 'group': page})
        other_line = picking.move_line_ids.filtered(lambda l: l.product_id == other)
        self.assertEqual(other_line.quantity, 1)
        self.assertEqual(other_line.location_dest_id, self.warehouse.lot_stock_id)

    def test_location_scan_without_explicit_row_never_relocates(self):
        destination = self._destination_child()
        session = self._session()
        self._scan(session)
        with self.assertRaisesRegex(UserError, 'Scan and select a unique'):
            self._scan(session, event='barcode_event_child001', payload={
                'raw': destination.barcode, 'group': session._rows()[0]['group']})
        self.assertEqual(session.picking_id.move_line_ids.location_dest_id, self.warehouse.lot_stock_id)

    def test_location_on_several_pages_opens_first_unfinished_page(self):
        first, second = self._picking(), self._picking()
        batch = self.env['stock.picking.batch'].create({'picking_type_id': self.warehouse.in_type_id.id,
            'picking_ids': [Command.set((first | second).ids)]})
        self.warehouse.lot_stock_id.barcode = 'SCAN-BATCH-STOCK'
        view = self.service.open_session('batch', batch.id, self.client)
        session = self.env['blue.barcode.session'].browse(view['id'])
        pages = list(dict.fromkeys(r['group'] for r in view['rows']))
        self.assertEqual(len(pages), 2)
        result = self._scan(session, payload={'raw': 'SCAN-BATCH-STOCK'})
        self.assertEqual(result['event']['group'], pages[0])
        result = self._scan(session, event='barcode_event_000002', payload={'raw': 'SCAN-BATCH-STOCK', 'group': pages[1]})
        self.assertEqual(result['event']['group'], pages[1])
        row = next(r for r in session._rows() if r['group'] == pages[0])
        self._scan(session, event='barcode_event_000003', payload={'row_key': row['key'], 'total': 10, 'group': pages[0]})
        result = self._scan(session, event='barcode_event_000004', payload={'raw': 'SCAN-BATCH-STOCK'})
        self.assertEqual(result['event']['group'], pages[1])
        self._scan(session, event='barcode_event_000005', payload={'raw': self.product.barcode, 'group': pages[1]})
        picking = self.env['stock.picking'].browse(next(r['picking_id'] for r in session._rows() if r['group'] == pages[1]))
        self.assertEqual(picking.move_line_ids.quantity, 1)

    def test_source_then_destination_keeps_both_confirmed_locations(self):
        picking = self._picking()
        picking.location_id.barcode = 'SCAN-ROUTE-SOURCE'
        self.warehouse.lot_stock_id.barcode = 'SCAN-ROUTE-STOCK'
        session = self._session(picking)
        self._scan(session, payload={'raw': 'SCAN-ROUTE-SOURCE'})
        self._scan(session, event='barcode_event_000002', payload={'raw': 'SCAN-ROUTE-STOCK'})
        self.assertEqual(session.scan_context.get('location_id'), picking.location_id.id)
        self.assertEqual(session.scan_context.get('destination_id'), self.warehouse.lot_stock_id.id)
        self._scan(session, event='barcode_event_000003')
        self.assertEqual(picking.move_line_ids.quantity, 1)

    def _mixed_receipt_routes(self, shared_destination=False, nested_destination=False):
        locations = self.env['stock.location']
        supplier = self.warehouse.in_type_id.default_location_src_id
        source_a, source_b = locations.create([
            {'name': 'Route source A', 'location_id': supplier.id, 'usage': 'supplier',
             'barcode': 'SCAN-ROUTE-A'},
            {'name': 'Route source B', 'location_id': supplier.id, 'usage': 'supplier',
             'barcode': 'SCAN-ROUTE-B'},
        ])
        destination_x, destination_y = locations.create([
            {'name': 'Route destination X', 'location_id': self.warehouse.lot_stock_id.id, 'usage': 'internal',
             'barcode': 'SCAN-ROUTE-X'},
            {'name': 'Route destination Y', 'location_id': self.warehouse.lot_stock_id.id, 'usage': 'internal',
             'barcode': 'SCAN-ROUTE-Y'},
        ])
        if nested_destination:
            destination_y.location_id = destination_x
        first = self._picking(source=source_a, destination=destination_y if shared_destination else destination_x)
        second = self._picking(source=source_b, destination=destination_y)
        batch = self.env['stock.picking.batch'].create({'picking_type_id': first.picking_type_id.id,
            'picking_ids': [Command.set((first | second).ids)]})
        view = self.service.open_session('batch', batch.id, self.client)
        session = self.env['blue.barcode.session'].browse(view['id'])
        pages = {r['picking_id']: r['group'] for r in view['rows']}
        return session, first, second, destination_y, pages

    def test_destination_on_other_batch_route_clears_stale_source_before_product_scan(self):
        session, first, second, destination, pages = self._mixed_receipt_routes()
        self._scan(session, payload={'raw': first.location_id.barcode})
        self.assertEqual(session.scan_context.get('location_id'), first.location_id.id)
        selection = self._scan(session, event='barcode_event_000002',
                               payload={'raw': destination.barcode, 'group': pages[first.id]})
        self.assertEqual(selection['event']['group'], pages[second.id])
        self.assertNotIn('location_id', session.scan_context)
        self.assertEqual(session.scan_context.get('destination_id'), destination.id)

        self._scan(session, event='barcode_event_000003',
                   payload={'raw': self.product.barcode, 'group': pages[second.id]})

        self.assertFalse(first.move_line_ids.filtered('picked'))
        self.assertEqual(second.move_line_ids.filtered('picked').quantity, 1)

    def test_existing_child_route_navigates_without_relocating_highlighted_row(self):
        session, first, second, destination, pages = self._mixed_receipt_routes(nested_destination=True)
        self._scan(session, payload={'raw': first.location_id.barcode})
        scan = self._scan(session, event='barcode_event_000002',
                          payload={'raw': self.product.barcode, 'group': pages[first.id]})
        line = first.move_line_ids.filtered('picked')
        self.assertEqual(line.location_dest_id, first.location_dest_id)
        self.assertEqual(destination.location_id, line.location_dest_id)

        selection = self._scan(session, event='barcode_event_000003', payload={
            'raw': destination.barcode, 'row_key': scan['event']['key'], 'group': pages[first.id],
        })

        self.assertEqual(selection['event']['group'], pages[second.id])
        self.assertNotIn('moved_group', selection['event'])
        self.assertEqual(line.location_dest_id, first.location_dest_id)
        self.assertEqual(line.quantity, 1)
        self.assertNotIn('location_id', session.scan_context)
        self._scan(session, event='barcode_event_000004',
                   payload={'raw': self.product.barcode, 'group': pages[second.id]})
        self.assertEqual(second.move_line_ids.filtered('picked').location_dest_id, destination)
        self.assertEqual(second.move_line_ids.filtered('picked').quantity, 1)

    def test_shared_destination_prefers_page_compatible_with_confirmed_source(self):
        session, first, second, destination, pages = self._mixed_receipt_routes(shared_destination=True)
        self._scan(session, payload={'raw': first.location_id.barcode})
        selection = self._scan(session, event='barcode_event_000002',
                               payload={'raw': destination.barcode, 'group': pages[second.id]})
        self.assertEqual(selection['event']['group'], pages[first.id])
        self.assertEqual(session.scan_context.get('location_id'), first.location_id.id)
        self.assertEqual(session.scan_context.get('destination_id'), destination.id)
        self._scan(session, event='barcode_event_000003',
                   payload={'raw': self.product.barcode, 'group': pages[first.id]})
        self.assertEqual(first.move_line_ids.filtered('picked').quantity, 1)
        self.assertFalse(second.move_line_ids.filtered('picked'))

    def test_second_terminal_requires_explicit_takeover(self):
        session = self._session()
        with self.assertRaises(UserError):
            self.service.open_session('picking', session.picking_id.id, 'client_barcode_000002')
        other = self.service.open_session('picking', session.picking_id.id, 'client_barcode_000002', takeover=True)
        self.assertNotEqual(other['id'], session.id)
        self.assertEqual(session.state, 'closed')
        with self.assertRaises(UserError):
            self._scan(session)

    def test_external_demand_change_stops_stale_session(self):
        session = self._session()
        session.picking_id.move_ids.product_uom_qty = 4
        with self.assertRaises(UserError):
            self._scan(session)
        self.assertFalse(session.event_ids)

    def test_arbitrary_crud_blocked(self):
        session = self._session()
        with self.assertRaises(AccessError):
            session.write({'revision': 100})
        with self.assertRaises(AccessError):
            self.env['blue.barcode.event'].create({'session_id': session.id, 'event_key': 'injected', 'payload_hash': 'x', 'result': {}})
        with self.assertRaises(AccessError):
            session.unlink()

    def test_other_user_cannot_use_session(self):
        session = self._session()
        other = new_test_user(self.env, login='barcode_other', groups='stock.group_stock_user', company_id=self.env.company.id)
        with self.assertRaises(AccessError):
            session.with_user(other).action_event(self.client, 'barcode_event_000001', 0, {'raw': self.product.barcode})

    def test_regular_stock_worker_can_scan_own_session(self):
        picking = self._picking()
        worker = new_test_user(self.env, login='barcode_worker', groups='stock.group_stock_user', company_id=self.env.company.id)
        view = self.service.with_user(worker).open_session('picking', picking.id, self.client)
        session = self.env['blue.barcode.session'].with_user(worker).browse(view['id'])
        session.action_event(self.client, 'barcode_event_000001', 0, {'raw': self.product.barcode})
        self.assertEqual(picking.move_line_ids.quantity, 1)

    def test_batch_keeps_picking_ownership(self):
        first, second = self._picking(), self._picking()
        batch = self.env['stock.picking.batch'].create({'picking_type_id': self.warehouse.in_type_id.id,
            'picking_ids': [Command.set((first | second).ids)]})
        view = self.service.open_session('batch', batch.id, self.client)
        session = self.env['blue.barcode.session'].browse(view['id'])
        with self.assertRaises(UserError):
            self._scan(session)
        row = next(r for r in view['rows'] if r['picking_id'] == second.id)
        self._scan(session, payload={'raw': self.product.barcode, 'group': row['group']})
        self.assertFalse(first.move_line_ids.filtered('picked'))
        self.assertEqual(second.move_line_ids.quantity, 1)

    def test_batch_resume_excludes_cancelled_pickings(self):
        first, second = self._picking(), self._picking()
        batch = self.env['stock.picking.batch'].create({'picking_type_id': self.warehouse.in_type_id.id,
            'picking_ids': [Command.set((first | second).ids)]})
        first.action_cancel()
        view = self.service.open_session('batch', batch.id, self.client)
        self.assertTrue(view['rows'])
        self.assertEqual({row['picking_id'] for row in view['rows']}, {second.id})

    def test_home_lookup_is_readonly(self):
        root = self.warehouse.lot_stock_id
        root.barcode = 'SCAN_LOCATION_1'
        before = self.env['stock.picking'].search_count([])
        matches = self.service.lookup(root.barcode)
        self.assertEqual(matches, [{'id': root.id, 'kind': 'location', 'name': root.display_name}])
        self.assertEqual(self.env['stock.picking'].search_count([]), before)
        self.assertEqual(len(self.service.menu_entries()), 4)

    def test_native_validation_records_only_scanned_quantity(self):
        session = self._session(self._picking(1))
        self._scan(session)
        result = session.action_execute(self.client, session.revision, 'validate')
        self.assertFalse(result['action'])
        self.assertEqual(session.picking_id.state, 'done')
        self.assertEqual(session.picking_id.move_ids.quantity, 1)

    def test_product_then_lot_counts_only_after_complete(self):
        self.product.tracking = 'lot'
        lot = self.env['stock.lot'].create({'name': 'LOT-SCAN-1', 'product_id': self.product.id, 'company_id': self.env.company.id})
        session = self._session()
        result = self._scan(session)
        self.assertTrue(result['event']['pending'])
        self.assertFalse(session.picking_id.move_line_ids.picked)
        self._scan(session, event='barcode_event_000002', payload={'raw': lot.name})
        self.assertEqual(session.picking_id.move_line_ids.lot_id, lot)
        self.assertEqual(session.picking_id.move_line_ids.quantity, 1)
        self.assertFalse((session.scan_context or {}).get('pending'))

    def test_new_lot_requires_manual_authorization(self):
        self.product.tracking = 'lot'
        session = self._session()
        self._scan(session)
        with self.assertRaises(UserError):
            self._scan(session, event='barcode_event_000002', payload={'raw': 'UNAUTHORIZED-LOT'})
        self.assertFalse(self.env['stock.lot'].search([('name', '=', 'UNAUTHORIZED-LOT')]))

    def test_cancel_pending_product_does_not_change_quantity(self):
        self.product.tracking = 'lot'
        session = self._session()
        self._scan(session)
        session.cancel_pending_product(self.client, session.revision)
        self.assertFalse((session.scan_context or {}).get('pending'))
        self.assertFalse(session.picking_id.move_line_ids.picked)

    def test_packaging_barcode_converts_once(self):
        box = self.env['uom.uom'].create({'name': 'Scan Box 12', 'relative_uom_id': self.product.uom_id.id, 'relative_factor': 12})
        self.env['product.uom'].create({'product_id': self.product.id, 'uom_id': box.id, 'barcode': 'SCANBOX12'})
        session = self._session(self._picking(100))
        self._scan(session, payload={'raw': 'SCANBOX12'})
        self.assertEqual(session.picking_id.move_line_ids.quantity, 12)
        explicit = {'quantity': 12, 'uom': self.product.uom_id.name, 'code': 'SCANBOX12'}
        self.assertEqual(session._quantity_in_product_uom(self.product, explicit), 12)

    def test_event_status_distinguishes_saved_and_never_submitted(self):
        session = self._session()
        self._scan(session)
        self.assertTrue(session.event_status(self.client, 'barcode_event_000001')['found'])
        self.assertFalse(session.event_status(self.client, 'barcode_event_000002')['found'])

    def test_gs1_product_lot_quantity_uses_native_parser(self):
        nomenclature = self.env['barcode.nomenclature'].create({'name': 'Scan GS1', 'is_gs1_nomenclature': True})
        self.env['barcode.rule'].create([
            {'name': 'GTIN', 'barcode_nomenclature_id': nomenclature.id, 'type': 'product', 'encoding': 'gs1-128',
             'pattern': r'(01)(\d{14})', 'gs1_content_type': 'identifier', 'sequence': 1},
            {'name': 'Lot', 'barcode_nomenclature_id': nomenclature.id, 'type': 'lot', 'encoding': 'gs1-128',
             'pattern': r'(10)([A-Z0-9]+)', 'gs1_content_type': 'alpha', 'sequence': 2},
            {'name': 'Qty', 'barcode_nomenclature_id': nomenclature.id, 'type': 'quantity', 'encoding': 'gs1-128',
             'pattern': r'(30)(\d{1,8})', 'gs1_content_type': 'measure', 'sequence': 3}])
        self.env.company.nomenclature_id = nomenclature
        self.product.write({'tracking': 'lot', 'barcode': '09506000134352'})
        lot = self.env['stock.lot'].create({'name': 'LOT1', 'product_id': self.product.id, 'company_id': self.env.company.id})
        session = self._session(self._picking(100))
        self._scan(session, payload={'raw': '010950600013435210LOT1\x1d3012'})
        self.assertEqual(session.picking_id.move_line_ids.quantity, 12)
        self.assertEqual(session.picking_id.move_line_ids.lot_id, lot)

    def test_changed_manual_capability_invalidates_session(self):
        session = self._session()
        session.picking_id.picking_type_id.blue_barcode_allow_overquantity = True
        with self.assertRaises(UserError):
            self._scan(session)

    def test_pack_action_requires_capability_and_selected_group(self):
        picking = self._picking()
        picking.picking_type_id.blue_barcode_allow_pack = True
        session = self._session(picking)
        self._scan(session)
        group = session._rows()[0]['group']
        result = session.action_execute(self.client, session.revision, 'pack', group)
        self.assertEqual(len(picking.move_line_ids.result_package_id), 1)
        self.assertEqual(picking.move_line_ids.quantity, 1)

    def test_confirmed_destination_cannot_count_into_different_page(self):
        picking = self._picking()
        first, second = self.env['stock.location'].create([
            {'name': 'Scan destination A', 'location_id': self.warehouse.lot_stock_id.id,
             'company_id': self.env.company.id, 'barcode': 'SCAN_DEST_A'},
            {'name': 'Scan destination B', 'location_id': self.warehouse.lot_stock_id.id,
             'company_id': self.env.company.id, 'barcode': 'SCAN_DEST_B'}])
        picking.move_line_ids.location_dest_id = first
        move = self.env['stock.move'].create({'picking_id': picking.id, 'product_id': self.product.id,
            'product_uom_qty': 10, 'uom_id': self.product.uom_id.id,
            'location_id': picking.location_id.id, 'location_dest_id': second.id})
        move._action_confirm()
        session = self._session(picking)
        self._scan(session, payload={'raw': first.barcode})
        group = next(row['group'] for row in session._rows() if row['destination_id'] == second.id)
        with self.assertRaises(UserError):
            self._scan(session, event='barcode_event_000002', payload={'raw': self.product.barcode, 'group': group})
        self.assertFalse(picking.move_line_ids.filtered('picked'))

    def test_product_details_include_metadata_and_stock_distribution(self):
        self.product.write({'default_code': 'DETAIL-REF', 'description_sale': 'Details description'})
        self.env['stock.quant']._update_available_quantity(self.product, self.warehouse.lot_stock_id, 7)
        details = self.service.details('product', self.product.id)
        self.assertEqual(details['reference'], 'DETAIL-REF')
        self.assertEqual(details['description'], 'Details description')
        self.assertEqual(details['quantity'], 7)
        self.assertEqual(details['available'], 7)
        self.assertEqual(details['rows'][0]['location_id'], self.warehouse.lot_stock_id.id)
        self.assertEqual(details['rows'][0]['product_id'], self.product.id)

    def test_parent_location_details_include_children_and_descendant_stock(self):
        child = self.env['stock.location'].create({'name': 'Details child', 'location_id': self.warehouse.lot_stock_id.id,
                                                   'company_id': self.env.company.id})
        self.env['stock.quant']._update_available_quantity(self.product, child, 4)
        details = self.service.details('location', self.warehouse.lot_stock_id.id)
        self.assertIn(child.id, [item['id'] for item in details['children']])
        self.assertEqual(details['rows'][0]['location_id'], child.id)
        self.assertEqual(details['rows'][0]['quantity'], 4)

    def test_product_query_does_not_navigate_to_location_or_picking(self):
        self.warehouse.lot_stock_id.barcode = 'SCOPED_LOCATION'
        self.assertFalse(self.service.lookup('SCOPED_LOCATION', 'product'))
        self.assertEqual(self.service.lookup('SCOPED_LOCATION', 'location')[0]['kind'], 'location')
        self.assertEqual(self.service.lookup(self.product.barcode, 'product')[0]['kind'], 'product')

    def test_selected_other_product_does_not_block_next_scan(self):
        picking = self._picking()
        other = self.env['product.product'].create({'name': 'Scan other', 'barcode': 'SCAN-OTHER', 'is_storable': True})
        move = self.env['stock.move'].create({'picking_id': picking.id, 'product_id': other.id, 'product_uom_qty': 10,
            'uom_id': other.uom_id.id, 'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id})
        move._action_confirm()
        session = self._session(picking)
        first = next(row for row in session._rows() if row['product_id'] == self.product.id)
        self._scan(session, payload={'raw': other.barcode, 'row_key': first['key'], 'group': first['group']})
        self.assertEqual(move.move_line_ids.quantity, 1)
        self.assertFalse(picking.move_line_ids.filtered(lambda line: line.product_id == self.product and line.picked))

    def test_location_scan_cannot_silently_cancel_pending_tracking(self):
        self.product.tracking = 'lot'
        self.warehouse.lot_stock_id.barcode = 'TRACKING_DEST'
        session = self._session()
        self._scan(session)
        with self.assertRaises(UserError):
            self._scan(session, event='barcode_event_000002', payload={'raw': 'TRACKING_DEST'})
        self.assertTrue(session.scan_context['pending'])
        self.assertFalse(session.picking_id.move_line_ids.filtered('picked'))

    def test_reopen_keeps_document_demand_separate_from_scanned_quantity(self):
        session = self._session(self._picking(20))
        self._scan(session)
        session.action_release(self.client)
        view = self.service.open_session('picking', session.picking_id.id, self.client)
        self.assertEqual(view['rows'][0]['quantity'], 1)
        self.assertEqual(view['rows'][0]['expected'], 20)

    def test_nonfinite_totals_are_explicit_business_rejections(self):
        session = self._session()
        row_key = session._rows()[0]['key']
        for invalid in (float('nan'), float('inf'), float('-inf'), True):
            with self.subTest(value=str(invalid)), self.assertRaises(ValidationError):
                self._scan(session, payload={'row_key': row_key, 'total': invalid})
        self.assertFalse(session.event_ids)
        self.assertEqual(session.revision, 0)
        self.assertEqual(session._rows()[0]['quantity'], 0)

    def test_cancelled_document_rejects_new_events(self):
        session = self._session()
        self._scan(session)
        session.picking_id.action_cancel()
        with self.assertRaises(UserError):
            self._scan(session, event='barcode_event_000002')
        self.assertEqual(len(session.event_ids), 1)
        self.assertEqual(session.revision, 1)

    def test_unauthorized_followup_rolls_back_the_entire_count(self):
        session = self._session()

        def forbidden(records, parsed, candidates):
            return {'action': 'count', 'keys': [candidates[0]['key']], 'reason': '', 'after': 'wcs'}

        with patch.object(type(session), '_decide', autospec=True, side_effect=forbidden):
            with self.assertRaises(ValidationError):
                self._scan(session)
        self.assertEqual(session._rows()[0]['quantity'], 0)
        self.assertFalse(session.event_ids)
        self.assertEqual(session.revision, 0)

    def test_switching_current_company_cannot_reuse_a_session(self):
        session = self._session()
        company = self.env['res.company'].create({'name': 'Other barcode company'})
        self.env.user.company_ids = [Command.link(company.id)]
        foreign = session.with_context(allowed_company_ids=[company.id, self.env.company.id])
        with self.assertRaises(AccessError):
            foreign.action_event(self.client, 'barcode_event_000001', 0, {'raw': self.product.barcode})
        self.assertFalse(session.event_ids)
