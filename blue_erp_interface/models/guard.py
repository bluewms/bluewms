from odoo.exceptions import AccessError

ERP_TOKEN = object()


def internal(records):
    if records.env.context.get('blue_erp_token') is not ERP_TOKEN:
        raise AccessError(records.env._('Manage records through the ERP interface business workflow.'))


def manager(records):
    if not records.env.user.has_group('stock.group_stock_manager'):
        raise AccessError(records.env._('Only inventory managers can manage ERP interfaces.'))
    records.check_access('write')
