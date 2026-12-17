# -*- coding: utf-8 -*-
from odoo import api, fields, models


class QueryAuditWhitelist(models.Model):
    _name = 'query.audit.whitelist'
    _description = 'Whitelist'
    _order = 'user_id'

    user_id = fields.Many2one(
        'res.users',
        string='Usuario',
        required=True,
        ondelete='cascade',
        index=True,
    )
    login = fields.Char(related='user_id.login', string='Login', readonly=True)
    active = fields.Boolean(string='Activo', default=True)
    note = fields.Char(string='Nota')

    _sql_constraints = [
        ('user_unique', 'unique(user_id)', 'El usuario ya existe en la Whitelist.'),
    ]

    @api.model
    def _get_whitelisted_user_ids(self):
        return self.sudo().search([('active', '=', True)]).mapped('user_id').ids
