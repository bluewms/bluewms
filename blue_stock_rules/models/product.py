# Adapted from stock_no_negative and stock_location_lockdown.
# Copyright 2015-2019 Akretion, Alexis de Lattre
# Copyright 2018 ForgeFlow, Jordi Ballester
# Copyright 2026 宁波宝蓝物流科技有限公司
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.html).

from odoo import api, fields, models
from odoo.exceptions import AccessError


def _check_policy_permission(env, values):
    if 'allow_negative_stock' in values and not env.user.has_group('stock.group_stock_manager'):
        raise AccessError(env._('Only inventory managers can change negative-stock exceptions.'))


class ProductCategory(models.Model):
    _inherit = 'product.category'

    allow_negative_stock = fields.Boolean('Allow negative stock', help='Allow negative stock for storable products directly in this category. Child categories do not inherit this setting.')

    @api.model_create_multi
    def create(self, values_list):
        for values in values_list:
            if values.get('allow_negative_stock'):
                _check_policy_permission(self.env, values)
        return super().create(values_list)

    def write(self, values):
        _check_policy_permission(self.env, values)
        return super().write(values)


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    allow_negative_stock = fields.Boolean('Allow negative stock', help='Negative stock is blocked by default for storable products in internal and transit locations. Only explicitly permitted products, categories or locations are exceptions.')

    @api.model_create_multi
    def create(self, values_list):
        for values in values_list:
            if values.get('allow_negative_stock'):
                _check_policy_permission(self.env, values)
        return super().create(values_list)

    def write(self, values):
        _check_policy_permission(self.env, values)
        return super().write(values)
