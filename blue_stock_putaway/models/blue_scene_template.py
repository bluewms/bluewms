from odoo import fields, models


class BlueSceneTemplate(models.Model):
    _inherit = 'blue.scene.template'

    requires_batch_names = fields.Boolean('Additional rules require a lot number', default=False)
