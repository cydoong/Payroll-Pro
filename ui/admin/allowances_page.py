"""
ui.admin.allowances_page
============================
Allowance & Deduction type management, exact port of
admin/allowances.php (tabbed: Allowances | Deductions).

Extended with calc_type/amount: a default (fixed peso or % of monthly
basic salary) that pre-fills — still fully editable per payroll run —
the Process Payroll dialog instead of every line item starting blank
at ₱0 every single time. Auto-computed rows (SSS/PhilHealth/Pag-IBIG,
Late/Absence/Undertime, Holiday Premiums) don't get a default amount
field at all here — they're always computed fresh from the
contribution tables / attendance log / holiday calendar, never a
stored flat figure.
"""
from __future__ import annotations

from PyQt6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QTabWidget, QTextEdit, QVBoxLayout, QWidget

import core.reference_service as rs
from database.db_manager import get_db
from ui import theme
from ui.widgets.common import Badge, SectionHeader, confirm, make_button
from ui.widgets.dialogs import BaseFormDialog
from ui.widgets.table import DataTable, action_bar

CALC_TYPE_LABELS = [("fixed", "Fixed Amount (\u20b1)"), ("percent_of_basic", "% of Monthly Basic Salary")]


class TypeFormDialog(BaseFormDialog):
    def __init__(self, parent, kind: str, editing=None):
        flag_label = "Taxable" if kind == "allowance" else "Mandatory"
        title = f"Edit {kind.title()} Type" if editing else f"Add {kind.title()} Type"
        super().__init__(title, parent=parent, width=460)
        self.kind = kind
        self.name = QLineEdit()
        self.description = QTextEdit()
        self.description.setFixedHeight(60)
        self.flag = QCheckBox(flag_label)
        self.add_row("Name*", self.name)
        self.add_row("Description", self.description)
        self.add_row("", self.flag)

        is_auto = bool(editing and getattr(editing, "auto_type", None))
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        self.calc_type = QComboBox()
        for value, label in CALC_TYPE_LABELS:
            self.calc_type.addItem(label, value)
        self.amount = QDoubleSpinBox()
        self.amount.setRange(0, 1_000_000)
        self.amount.setDecimals(2)
        rl.addWidget(self.calc_type, 1)
        rl.addWidget(self.amount, 1)
        self.calc_type.currentIndexChanged.connect(self._sync_amount_prefix)
        self._sync_amount_prefix()
        self.add_row("Default Amount", row)
        if is_auto:
            self.calc_type.setEnabled(False)
            self.amount.setEnabled(False)
            hint = QLabel("This type is auto-computed each payroll run \u2014 no default amount to set here.")
            hint.setStyleSheet(f"color:{theme.TEXT_MUTED}; font-size:11px;")
            hint.setWordWrap(True)
            self.add_full_row(hint)

        if editing:
            self.name.setText(editing.type_name)
            self.description.setPlainText(editing.description or "")
            self.flag.setChecked(editing.is_taxable if kind == "allowance" else editing.is_mandatory)
            calc_type = getattr(editing, "calc_type", "fixed") or "fixed"
            idx = self.calc_type.findData(calc_type)
            if idx >= 0:
                self.calc_type.setCurrentIndex(idx)
            self.amount.setValue(float(getattr(editing, "amount", 0) or 0))

    def _sync_amount_prefix(self):
        if self.calc_type.currentData() == "percent_of_basic":
            self.amount.setPrefix("")
            self.amount.setSuffix(" %")
            self.amount.setRange(0, 100)
        else:
            self.amount.setPrefix("\u20b1 ")
            self.amount.setSuffix("")
            self.amount.setRange(0, 1_000_000)


class AllowancesPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setSpacing(16)
        header = SectionHeader("Allowances & Deductions", "Manage compensation and deduction types")
        lay.addWidget(header)

        tabs = QTabWidget()
        self.allow_table = DataTable(["Name", "Description", "Taxable", "Default Amount", "Actions"])
        self.deduct_table = DataTable(["Name", "Description", "Mandatory", "Default Amount", "Actions"])
        allow_wrap = QWidget()
        aw_lay = QVBoxLayout(allow_wrap)
        add_allow_btn = make_button("+ Add Allowance Type", "primary")
        add_allow_btn.clicked.connect(self.open_add_allowance)
        aw_lay.addWidget(add_allow_btn)
        aw_lay.addWidget(self.allow_table)
        deduct_wrap = QWidget()
        dw_lay = QVBoxLayout(deduct_wrap)
        add_deduct_btn = make_button("+ Add Deduction Type", "primary")
        add_deduct_btn.clicked.connect(self.open_add_deduction)
        dw_lay.addWidget(add_deduct_btn)
        dw_lay.addWidget(self.deduct_table)
        tabs.addTab(allow_wrap, "Allowances")
        tabs.addTab(deduct_wrap, "Deductions")
        lay.addWidget(tabs, 1)

        self.refresh()

    @staticmethod
    def _amount_label(row) -> str:
        if getattr(row, "auto_type", None):
            return "Auto-computed"
        calc_type = getattr(row, "calc_type", "fixed") or "fixed"
        amount = float(getattr(row, "amount", 0) or 0)
        if amount <= 0:
            return "\u2014 (manual each run)"
        if calc_type == "percent_of_basic":
            return f"{amount:g}% of basic"
        return f"\u20b1{amount:,.2f}"

    def refresh(self):
        db = get_db()
        with db.session() as s:
            allowances = rs.list_allowance_types(s)
            deductions = rs.list_deduction_types(s)

        self.allow_table.clear_rows()
        for a in allowances:
            r = self.allow_table.add_row([a.type_name, a.description or "\u2014", "", self._amount_label(a), None])
            self.allow_table.set_widget(r, 2, Badge("Yes" if a.is_taxable else "No",
                                                       theme.WARNING if a.is_taxable else theme.TEXT_MUTED))
            actions = action_bar([
                ("\u270F\uFE0F", "ghost", lambda _, x=a: self.open_edit_allowance(x), "Edit allowance type"),
                ("\U0001F5D1\uFE0F", "danger", lambda _, x=a: self.delete_allowance(x), "Delete allowance type"),
            ])
            self.allow_table.set_widget(r, 4, actions)

        self.deduct_table.clear_rows()
        for d in deductions:
            r = self.deduct_table.add_row([d.type_name, d.description or "\u2014", "", self._amount_label(d), None])
            self.deduct_table.set_widget(r, 2, Badge("Yes" if d.is_mandatory else "No",
                                                        theme.DANGER if d.is_mandatory else theme.TEXT_MUTED))
            actions = action_bar([
                ("\u270F\uFE0F", "ghost", lambda _, x=d: self.open_edit_deduction(x), "Edit deduction type"),
                ("\U0001F5D1\uFE0F", "danger", lambda _, x=d: self.delete_deduction(x), "Delete deduction type"),
            ])
            self.deduct_table.set_widget(r, 4, actions)

    # ------------------------------------------------------------------
    def open_add_allowance(self):
        dlg = TypeFormDialog(self, "allowance")
        dlg.save_btn.clicked.connect(lambda: self._submit_add_allowance(dlg))
        dlg.exec()

    def _submit_add_allowance(self, dlg):
        dlg.clear_error()
        db = get_db()
        with db.session() as s:
            result = rs.add_allowance_type(s, dlg.name.text().strip(), dlg.description.toPlainText().strip(),
                                            dlg.flag.isChecked(), dlg.calc_type.currentData(), dlg.amount.value())
        if not result.success:
            dlg.show_error(result.error)
            return
        dlg.accept()
        self.refresh()

    def open_edit_allowance(self, row):
        dlg = TypeFormDialog(self, "allowance", editing=row)
        dlg.save_btn.clicked.connect(lambda: self._submit_edit_allowance(dlg, row.allowance_type_id))
        dlg.exec()

    def _submit_edit_allowance(self, dlg, type_id):
        db = get_db()
        with db.session() as s:
            result = rs.edit_allowance_type(s, type_id, dlg.name.text().strip(),
                                             dlg.description.toPlainText().strip(), dlg.flag.isChecked(),
                                             dlg.calc_type.currentData(), dlg.amount.value())
        if not result.success:
            dlg.show_error(result.error)
            return
        dlg.accept()
        self.refresh()

    def delete_allowance(self, row):
        if not confirm(self, "Delete Allowance Type?", f'Delete "{row.type_name}"?', danger=True):
            return
        db = get_db()
        with db.session() as s:
            rs.delete_allowance_type(s, row.allowance_type_id)
        self.refresh()

    def open_add_deduction(self):
        dlg = TypeFormDialog(self, "deduction")
        dlg.save_btn.clicked.connect(lambda: self._submit_add_deduction(dlg))
        dlg.exec()

    def _submit_add_deduction(self, dlg):
        dlg.clear_error()
        db = get_db()
        with db.session() as s:
            result = rs.add_deduction_type(s, dlg.name.text().strip(), dlg.description.toPlainText().strip(),
                                            dlg.flag.isChecked(), dlg.calc_type.currentData(), dlg.amount.value())
        if not result.success:
            dlg.show_error(result.error)
            return
        dlg.accept()
        self.refresh()

    def open_edit_deduction(self, row):
        dlg = TypeFormDialog(self, "deduction", editing=row)
        dlg.save_btn.clicked.connect(lambda: self._submit_edit_deduction(dlg, row.deduction_type_id))
        dlg.exec()

    def _submit_edit_deduction(self, dlg, type_id):
        db = get_db()
        with db.session() as s:
            result = rs.edit_deduction_type(s, type_id, dlg.name.text().strip(),
                                             dlg.description.toPlainText().strip(), dlg.flag.isChecked(),
                                             dlg.calc_type.currentData(), dlg.amount.value())
        if not result.success:
            dlg.show_error(result.error)
            return
        dlg.accept()
        self.refresh()

    def delete_deduction(self, row):
        if not confirm(self, "Delete Deduction Type?", f'Delete "{row.type_name}"?', danger=True):
            return
        db = get_db()
        with db.session() as s:
            rs.delete_deduction_type(s, row.deduction_type_id)
        self.refresh()
