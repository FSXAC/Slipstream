from __future__ import annotations

import pytest

from agents.printer import print_batch, print_slip, print_task, print_tasks
from db.models import Task
from db.queries import get_todays_prints
from tests.helpers import DummyPrinter


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def printer():
    return DummyPrinter()


SLIP = '┌────────────────────────────────────────┐\n│ TASK                       2026-06-07  │\n└────────────────────────────────────────┘'


# ── print_slip ────────────────────────────────────────────────────────────────

class TestPrintSlip:
    def test_returns_true_on_success(self, printer):
        assert print_slip(SLIP, _printer=printer) is True

    def test_slip_text_sent_to_printer(self, printer):
        print_slip(SLIP, _printer=printer)
        assert SLIP in printer.getvalue()

    def test_cut_called_after_text(self, printer):
        print_slip(SLIP, _printer=printer)
        assert '-' * 42 in printer.getvalue()

    def test_logs_pending_on_success(self, db_conn, printer):
        print_slip(SLIP, print_type='morning', conn=db_conn, _printer=printer)
        db_conn.commit()
        logs = get_todays_prints(db_conn)
        assert len(logs) == 1
        assert logs[0].slip_text == SLIP
        assert logs[0].print_type == 'morning'
        assert logs[0].outcome == 'pending'

    def test_logs_task_id_when_provided(self, db_conn, printer):
        print_slip(SLIP, task_id='abc-123', conn=db_conn, _printer=printer)
        db_conn.commit()
        logs = get_todays_prints(db_conn)
        assert logs[0].task_id == 'abc-123'

    def test_returns_false_on_printer_error(self):
        class FailPrinter:
            def text(self, s): raise OSError('offline')
            def cut(self): pass
        assert print_slip(SLIP, _printer=FailPrinter()) is False

    def test_logs_error_outcome_on_failure(self, db_conn):
        class FailPrinter:
            def text(self, s): raise OSError('offline')
            def cut(self): pass
        print_slip(SLIP, conn=db_conn, _printer=FailPrinter())
        db_conn.commit()
        logs = get_todays_prints(db_conn)
        assert logs[0].outcome == 'error'

    def test_no_db_conn_still_prints(self, printer):
        result = print_slip(SLIP, conn=None, _printer=printer)
        assert result is True
        assert SLIP in printer.getvalue()

    def test_connect_failure_returns_false(self, db_conn):
        class ExplodingPrinter:
            def __init__(self): raise RuntimeError('no device')
        # Simulate _connect() raising by passing a callable that raises
        import agents.printer as mod
        original = mod._connect
        mod._connect = lambda: (_ for _ in ()).throw(RuntimeError('no device'))
        try:
            result = print_slip(SLIP, conn=db_conn)
            assert result is False
        finally:
            mod._connect = original


# ── print_batch ───────────────────────────────────────────────────────────────

class TestPrintBatch:
    def test_returns_true_on_success(self, printer):
        assert print_batch(['a', 'b', 'c'], _printer=printer) is True

    def test_all_slips_sent(self, printer):
        slips = ['slip one', 'slip two', 'slip three']
        print_batch(slips, _printer=printer)
        output = printer.getvalue()
        for s in slips:
            assert s in output

    def test_cut_after_each_slip(self, printer):
        print_batch(['a', 'b', 'c'], _printer=printer)
        assert printer.getvalue().count('-' * 42) == 3

    def test_empty_batch_returns_true(self, printer):
        assert print_batch([], _printer=printer) is True

    def test_logs_one_entry_per_slip(self, db_conn, printer):
        slips = ['slip one', 'slip two']
        print_batch(slips, print_type='morning', conn=db_conn, _printer=printer)
        db_conn.commit()
        logs = get_todays_prints(db_conn)
        assert len(logs) == 2
        assert all(l.outcome == 'pending' for l in logs)
        assert all(l.print_type == 'morning' for l in logs)

    def test_task_ids_paired_with_slips(self, db_conn, printer):
        print_batch(['s1', 's2'], task_ids=['id-1', 'id-2'], conn=db_conn, _printer=printer)
        db_conn.commit()
        logs = get_todays_prints(db_conn)
        task_ids = {l.task_id for l in logs}
        assert task_ids == {'id-1', 'id-2'}

    def test_returns_false_on_printer_error(self):
        class FailPrinter:
            def text(self, s): raise OSError('offline')
            def cut(self): pass
        assert print_batch(['a', 'b'], _printer=FailPrinter()) is False

    def test_no_db_conn_still_prints(self, printer):
        result = print_batch(['a', 'b'], conn=None, _printer=printer)
        assert result is True

    def test_print_type_recorded(self, db_conn, printer):
        print_batch(['slip'], print_type='on_demand', conn=db_conn, _printer=printer)
        db_conn.commit()
        logs = get_todays_prints(db_conn)
        assert logs[0].print_type == 'on_demand'


# ── Integration: formatter + printer ─────────────────────────────────────────

class TestFormatterPrinterIntegration:
    def test_morning_batch_round_trip(self, db_conn, printer, tmp_path):
        """Format a realistic morning batch and print it via DummyPrinter."""
        from datetime import date
        from agents.formatter import render_oneoff
        from db.models import Task
        from tests.helpers import print_slips_to_file

        today = date(2026, 6, 7)
        tasks = [
            Task(title='Write tests', energy_score=3, estimated_minutes=30),
            Task(title='Review PRs',  energy_score=2, estimated_minutes=20),
        ]
        slips = [render_oneoff(t, today=today) for t in tasks]
        qr_data_list = [t.title for t in tasks]

        result = print_batch(
            slips, print_type='morning', conn=db_conn,
            qr_data_list=qr_data_list, _printer=printer,
        )
        db_conn.commit()
        assert result is True

        logs = get_todays_prints(db_conn)
        assert len(logs) == 2

        # Write preview file
        out = tmp_path / 'morning_batch.txt'
        print_slips_to_file(slips, out)
        content = out.read_text(encoding='utf-8')
        assert 'Write tests' in content
        assert 'Review PRs' in content


# ── Task-level API ────────────────────────────────────────────────────────────

class TestPrintTask:
    def test_returns_true(self, printer):
        task = Task(title='Call dentist', energy_score=2, estimated_minutes=15)
        assert print_task(task, _printer=printer) is True

    def test_title_in_output(self, printer):
        task = Task(title='Call dentist', energy_score=2)
        print_task(task, _printer=printer)
        assert 'Call dentist' in printer.getvalue()

    def test_qr_emitted(self, printer):
        task = Task(title='Call dentist')
        print_task(task, _printer=printer)
        assert '[QR:Call dentist]' in printer.getvalue()

    def test_logs_to_db(self, db_conn, printer):
        task = Task(title='Call dentist', energy_score=2)
        print_task(task, conn=db_conn, _printer=printer)
        db_conn.commit()
        logs = get_todays_prints(db_conn)
        assert len(logs) == 1
        assert logs[0].task_id == task.id
        assert logs[0].outcome == 'pending'

    def test_print_type_recorded(self, db_conn, printer):
        task = Task(title='Side project', energy_score=4)
        print_task(task, print_type='on_demand', conn=db_conn, _printer=printer)
        db_conn.commit()
        logs = get_todays_prints(db_conn)
        assert logs[0].print_type == 'on_demand'

    def test_returns_false_on_printer_error(self):
        class FailPrinter:
            def text(self, s): raise OSError('offline')
            def cut(self): pass
        task = Task(title='Fail task')
        assert print_task(task, _printer=FailPrinter()) is False


class TestPrintTasks:
    def test_returns_true(self, printer):
        tasks = [Task(title='A'), Task(title='B')]
        assert print_tasks(tasks, _printer=printer) is True

    def test_all_titles_in_output(self, printer):
        tasks = [Task(title='Alpha'), Task(title='Beta'), Task(title='Gamma')]
        print_tasks(tasks, _printer=printer)
        output = printer.getvalue()
        for t in tasks:
            assert t.title in output

    def test_qr_per_task(self, printer):
        tasks = [Task(title='First'), Task(title='Second')]
        print_tasks(tasks, _printer=printer)
        output = printer.getvalue()
        assert '[QR:First]' in output
        assert '[QR:Second]' in output

    def test_logs_one_entry_per_task(self, db_conn, printer):
        tasks = [Task(title='X', energy_score=1), Task(title='Y', energy_score=2)]
        print_tasks(tasks, print_type='morning', conn=db_conn, _printer=printer)
        db_conn.commit()
        logs = get_todays_prints(db_conn)
        assert len(logs) == 2
        assert all(l.outcome == 'pending' for l in logs)

    def test_task_ids_in_log(self, db_conn, printer):
        tasks = [Task(title='A'), Task(title='B')]
        print_tasks(tasks, conn=db_conn, _printer=printer)
        db_conn.commit()
        logs = get_todays_prints(db_conn)
        logged_ids = {l.task_id for l in logs}
        assert logged_ids == {tasks[0].id, tasks[1].id}

    def test_empty_list_returns_true(self, printer):
        assert print_tasks([], _printer=printer) is True

    def test_returns_false_on_error(self):
        class FailPrinter:
            def text(self, s): raise OSError('offline')
            def cut(self): pass
        tasks = [Task(title='A'), Task(title='B')]
        assert print_tasks(tasks, _printer=FailPrinter()) is False
