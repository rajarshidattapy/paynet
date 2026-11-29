# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay

"""One-time setup: the user's UPI ID, bank and primary SIM are collected
once on first launch; after that the setup screen never comes back on its
own, scan and pay opens straight to the scanner, and changes happen in
Settings. Also: Settings and History follow the colour theme."""

import os

os.environ.setdefault("KIVY_NO_ARGS", "1")

import pytest  # noqa: E402

from paynet import onboarding, theme  # noqa: E402
from paynet import setup as setup_logic  # noqa: E402
from paynet.app import PayNetApp  # noqa: E402
from paynet.setup import SetupData, SetupHelper  # noqa: E402

UPI_ID = "me@okaxis"


def _complete_setup(prefs, sim="airtel"):
    prefs.put("setup_completed", True)
    prefs.put(setup_logic.KEY_UPI_ID, UPI_ID)
    prefs.put("selected_bank", "bob")
    prefs.put("selected_primary_sim", sim)


def _finish_introduction(prefs):
    prefs.put(onboarding.APPEARANCE_COMPLETED, True)
    prefs.put(onboarding.WELCOME_COMPLETED, True)


@pytest.fixture
def app(tmp_path):
    def _make(configure=None):
        instance = PayNetApp(data_dir=str(tmp_path))
        if configure is not None:
            # Prefs live on disk under data_dir; seed through a throwaway
            # container-equivalent store before build() reads them.
            from paynet.db.settings import PrefsStore
            configure(PrefsStore(str(tmp_path), "PayNetPrefs"))
        instance.build()
        return instance
    return _make


# -- UPI ID rules -----------------------------------------------------------------


@pytest.mark.parametrize("upi_id", ["me@okaxis", "first.last-1@ybl",
                                    "  9876543210@paytm  "])
def test_valid_upi_ids(upi_id):
    assert setup_logic.is_valid_upi_id(upi_id)


@pytest.mark.parametrize("upi_id", ["", "me", "me@", "@okaxis", "me@ok axis",
                                    "me@1bank", "a@b"])
def test_invalid_upi_ids(upi_id):
    assert not setup_logic.is_valid_upi_id(upi_id)


def test_setup_requires_a_upi_id():
    missing = SetupData("sbi", "airtel", False, "", True)
    assert SetupHelper.validate_form(missing).error_message == \
        setup_logic.ERROR_ENTER_UPI_ID
    bad = SetupData("sbi", "airtel", False, "", True, upi_id="me")
    assert SetupHelper.validate_form(bad).error_message == \
        setup_logic.ERROR_INVALID_UPI_ID


def test_save_upi_id_rejects_invalid_and_trims(tmp_path):
    from paynet.db.settings import PrefsStore
    prefs = PrefsStore(str(tmp_path), "PayNetPrefs")
    assert not setup_logic.save_upi_id(prefs, "nope")
    assert setup_logic.get_upi_id(prefs) == ""
    assert setup_logic.save_upi_id(prefs, " me@okaxis ")
    assert setup_logic.get_upi_id(prefs) == "me@okaxis"


def test_setup_completion_needs_upi_bank_and_sim(tmp_path):
    from paynet.db.settings import PrefsStore
    prefs = PrefsStore(str(tmp_path), "PayNetPrefs")
    _complete_setup(prefs)
    assert setup_logic.is_setup_completed(prefs)
    for key in (setup_logic.KEY_UPI_ID, "selected_bank", "selected_primary_sim"):
        _complete_setup(prefs)
        prefs.remove(key)
        assert not setup_logic.is_setup_completed(prefs), key


def test_scan_ready_without_any_test_results(tmp_path):
    from paynet.db.settings import PrefsStore
    prefs = PrefsStore(str(tmp_path), "PayNetPrefs")
    _complete_setup(prefs)
    assert setup_logic.is_scan_to_pay_ready(prefs)
    assert setup_logic.is_pay_contact_ready(prefs)
    _complete_setup(prefs, sim="jio")
    assert not setup_logic.is_scan_to_pay_ready(prefs)


# -- first-run routing --------------------------------------------------------------


def test_first_launch_opens_setup(app):
    instance = app()
    assert instance.sm.current == "setup"


def test_saved_setup_goes_to_introduction_then_never_back(app):
    instance = app()
    instance._setup_helper.complete_setup(SetupData(
        "bob", "airtel", False, "", True, upi_id=UPI_ID))
    assert instance.sm.current == "appearance"
    assert setup_logic.is_setup_completed(instance.container.prefs)


def test_setup_goes_home_when_introduction_is_done(app):
    instance = app(_finish_introduction)
    instance._setup_helper.complete_setup(SetupData(
        "bob", "airtel", False, "", True, upi_id=UPI_ID))
    assert instance.sm.current == "home"


def test_relaunch_after_setup_starts_on_home(app):
    instance = app(lambda prefs: (_complete_setup(prefs),
                                  _finish_introduction(prefs)))
    assert instance.sm.current == "home"


def test_existing_install_without_upi_id_is_asked_once(app):
    def configure(prefs):
        _complete_setup(prefs)
        prefs.remove(setup_logic.KEY_UPI_ID)
        _finish_introduction(prefs)
    instance = app(configure)
    assert instance.sm.current == "setup"


def test_scan_opens_scanner_without_the_99_test(app):
    instance = app(lambda prefs: (_complete_setup(prefs),
                                  _finish_introduction(prefs)))
    assert instance.container.test_results.get_test_results() is None
    assert instance.home.is_ussd_ready
    instance._open_scanner()
    assert instance.sm.current == "qr_scanner"


def test_scan_before_setup_goes_to_setup(app):
    instance = app(_finish_introduction)
    instance.sm.current = "home"
    instance._open_scanner()
    assert instance.sm.current == "setup"


def test_jio_scan_is_blocked_with_a_message_not_setup(app):
    toasts = []
    instance = app(lambda prefs: (_complete_setup(prefs, sim="jio"),
                                  _finish_introduction(prefs)))
    instance._show_toast = toasts.append
    instance._open_scanner()
    assert instance.sm.current == "home"
    assert toasts == [setup_logic.BLOCKED_JIO]


def test_pay_contact_ready_after_setup(app):
    instance = app(lambda prefs: (_complete_setup(prefs),
                                  _finish_introduction(prefs)))
    assert instance._initiator().can_initiate_transfer("9123456780", "100")


# -- theme follows appearance ----------------------------------------------------------


def _settings_widget(instance):
    return instance._settings_widget


def test_settings_follow_the_colour_theme(app):
    instance = app(lambda prefs: (_complete_setup(prefs),
                                  _finish_introduction(prefs)))
    settings = _settings_widget(instance)
    start = settings._appearance.monochrome
    assert settings._accent is theme.accent_theme_for(start)

    settings._toggle_color()
    settings.refresh()  # what the deferred restyle runs
    assert settings._accent is theme.accent_theme_for(not start)
    assert instance.history._palette is theme.accent_theme_for(not start)


def test_history_rebuild_releases_old_listeners(app):
    instance = app(lambda prefs: (_complete_setup(prefs),
                                  _finish_introduction(prefs)))
    vm = instance.container.transaction_view_model
    before = len(vm.history_state._listeners)
    instance._apply_appearance()
    instance._apply_appearance()
    assert len(vm.history_state._listeners) == before


# -- settings UPI ID row ---------------------------------------------------------------


def test_settings_edits_upi_id(app):
    instance = app(lambda prefs: (_complete_setup(prefs),
                                  _finish_introduction(prefs)))
    settings = _settings_widget(instance)
    assert settings._upi_row._value.text == UPI_ID
    settings._open_sheet("upi")
    settings._upi_field.input.text = "bad"
    settings._save_upi_id()
    assert settings._upi_error.text
    assert setup_logic.get_upi_id(instance.container.prefs) == UPI_ID
    settings._upi_field.input.text = "new@ybl"
    settings._save_upi_id()
    assert setup_logic.get_upi_id(instance.container.prefs) == "new@ybl"
    assert settings._upi_row._value.text == "new@ybl"
    assert settings._sheet is None


def test_upi_field_strips_spaces(app):
    from paynet.ui.setup import UpiIdField
    field = UpiIdField()
    field.input.text = "me @ okaxis"
    assert field.text == "me@okaxis"


# -- input format hints -----------------------------------------------------------------


def test_every_input_shows_an_example_and_its_rules():
    from paynet.ui.pay_contact import (STR_AMOUNT_HELP, STR_MOBILE_HELP,
                                       PayContactDialog)
    from paynet.ui.setup import SETUP_UPI_PLACEHOLDER
    dialog = PayContactDialog(on_dismiss=lambda: None,
                              on_confirm=lambda *_: None)
    assert dialog.phone_field.input.hint_text == "e.g. 9876543210"
    assert dialog.phone_field.help_label.text == STR_MOBILE_HELP
    assert dialog.amount_field.input.hint_text == "e.g. 250"
    assert dialog.amount_field.help_label.text == STR_AMOUNT_HELP
    # The examples shown are themselves valid input.
    from paynet.payment.validation import is_valid_phone_number
    assert is_valid_phone_number("9876543210")
    assert setup_logic.is_valid_upi_id(SETUP_UPI_PLACEHOLDER.replace("e.g. ", ""))
    assert setup_logic.is_valid_upi_id("9876543210@ybl")
    assert setup_logic.is_valid_upi_id("priya.s@okhdfcbank")


def test_pay_dialog_card_grows_with_the_amount_error():
    from paynet.ui.pay_contact import PayContactDialog
    dialog = PayContactDialog(on_dismiss=lambda: None,
                              on_confirm=lambda *_: None)
    from kivy.clock import Clock
    Clock.tick()  # let the BoxLayouts measure themselves
    before = dialog._card.height
    dialog.amount_field.input.text = "6000"
    Clock.tick()
    assert dialog._card.height > before
