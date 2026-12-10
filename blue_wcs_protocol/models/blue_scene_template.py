from odoo import fields, models


class BlueSceneTemplate(models.Model):
    _inherit = 'blue.scene.template'

    hook_code = fields.Selection(selection_add=[('device_protocol', 'Device interfaces')],
                                 ondelete={'device_protocol': 'cascade'})
