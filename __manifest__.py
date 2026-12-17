# -*- coding: utf-8 -*-
{
    'name': 'Query & Export Audit (PG + Kafka)',
    'version': '18.0.1.0.0',
    'category': 'Technical',
    'summary': 'Auditoría de consultas, exportaciones Excel/CSV y API sobre pedidos y facturas.',
    'author': 'Wonderbrands Tech',
    'license': 'LGPL-3',
    'depends': [
        'web',
        'sale',
        'account',
    ],
    'post_load': 'post_load_hook',
    'data': [
        'security/audit_security.xml',
        'security/ir.model.access.csv',
        'data/audit_config_data.xml',
        'data/audit_models_data.xml',
        'views/query_audit_log_views.xml',
        'views/query_audit_model_views.xml',
        'views/query_audit_whitelist_views.xml',
        'wizards/reverse_search_wizard_views.xml',
        'wizards/audit_config_wizard_views.xml',
    ],
    'installable': True,
    'application': True,
    'auto_install': False,
}
