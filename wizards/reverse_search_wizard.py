# -*- coding: utf-8 -*-
import json

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class QueryAuditReverseWizard(models.TransientModel):
    _name = 'query.audit.reverse.wizard'
    _description = 'Búsqueda Inversa de Auditoría por Documento'

    model_name = fields.Selection(
        [
            ('sale.order', 'Pedido de Venta (sale.order)'),
            ('account.move', 'Factura / NC (account.move)'),
            ('sale.order.line', 'Línea de Pedido (sale.order.line)'),
            ('account.move.line', 'Apunte / Línea Factura (account.move.line)'),
        ],
        string='Modelo',
        required=True,
        default='sale.order',
    )
    sale_order_id = fields.Many2one('sale.order', string='Pedido de Venta')
    account_move_id = fields.Many2one('account.move', string='Factura / Nota de Crédito')
    record_id = fields.Integer(string='ID del Registro')

    @api.onchange('sale_order_id')
    def _onchange_sale_order_id(self):
        if self.sale_order_id:
            self.record_id = self.sale_order_id.id

    @api.onchange('account_move_id')
    def _onchange_account_move_id(self):
        if self.account_move_id:
            self.record_id = self.account_move_id.id

    def action_search(self):
        self.ensure_one()
        target_id = self.record_id
        if self.model_name == 'sale.order' and self.sale_order_id:
            target_id = self.sale_order_id.id
        elif self.model_name == 'account.move' and self.account_move_id:
            target_id = self.account_move_id.id

        if not target_id or target_id <= 0:
            raise UserError(_("Indica un documento o ID válido para buscar."))

        self.env.cr.execute("""
            SELECT id
            FROM query_audit_log
            WHERE model_name = %s
              AND record_ids IS NOT NULL
              AND (record_ids::jsonb) @> %s::jsonb
            ORDER BY event_date DESC, id DESC
            LIMIT 1000
        """, (self.model_name, json.dumps([int(target_id)])))
        matched_ids = [row[0] for row in self.env.cr.fetchall()]

        return {
            'type': 'ir.actions.act_window',
            'name': _('Consultas sobre %s #%s') % (self.model_name, target_id),
            'res_model': 'query.audit.log',
            'view_mode': 'list,form,pivot',
            'domain': [('id', 'in', matched_ids)],
            'target': 'current',
        }
