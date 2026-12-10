# Adapted from stock_no_negative and stock_location_lockdown.
# Copyright 2015-2019 Akretion, Alexis de Lattre
# Copyright 2018 ForgeFlow, Jordi Ballester
# Copyright 2026 宁波宝蓝物流科技有限公司
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.html).

from odoo import api, fields, models


class StockLocation(models.Model):
    _inherit = 'stock.location'

    block_stock_entrance = fields.Boolean('Block inbound stock', help='Block stock increases at this location and its children. Existing stock can be moved out.')
    allow_negative_stock = fields.Boolean('Allow negative stock', help='Allow negative stock for storable products at this location.')
    is_locking = fields.Boolean(help='Freeze stock movements and new reservations at this location and its children. Existing reservations can be released and operations can be cancelled.')

    blue_policy_blocked = fields.Boolean(
        'Restricted by location rules', compute='_compute_blue_policy_blocked', store=True, recursive=True,
    )

    @api.depends('is_locking', 'block_stock_entrance', 'location_id.blue_policy_blocked')
    def _compute_blue_policy_blocked(self):
        for location in self:
            location.blue_policy_blocked = bool(location.is_locking or location.block_stock_entrance or location.location_id.blue_policy_blocked)

    def _blue_stock_blocking_location(self, receiving=False):
        self.ensure_one()
        location = self
        while location:
            if location.is_locking or (receiving and location.block_stock_entrance):
                return location
            location = location.location_id
        return self.env['stock.location']

    def _check_can_be_used(self, product, quantity=0, package=None, location_qty=0):
        if self._blue_stock_blocking_location(receiving=True):
            return False
        return super()._check_can_be_used(product, quantity=quantity, package=package, location_qty=location_qty)

    @api.depends('blue_policy_blocked', 'child_ids.child_count', 'child_ids.child_none_count', 'state', 'location_rank', 'is_locking', 'active', 'usage')
    def _compute_child_count(self):
        super()._compute_child_count()
        for location in self:
            if location.blue_policy_blocked:
                location.child_none_count = 0
