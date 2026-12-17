# -*- coding: utf-8 -*-
from . import models
from . import controllers
from . import wizards
from .models.audit_engine import ensure_execute_cr_wrapped


def post_load_hook():
    ensure_execute_cr_wrapped()


post_load_hook()
