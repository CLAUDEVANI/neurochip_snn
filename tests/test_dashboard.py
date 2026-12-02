"""Testes de fumaça do dashboard Streamlit (executa o app sem navegador via AppTest)."""
import shutil
import subprocess
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "sim" / "dashboard_snn.py")
needs_iverilog = pytest.mark.skipif(shutil.which("iverilog") is None, reason="iverilog não instalado")


@pytest.fixture(autouse=True)
def _clean_cache():
    st.cache_data.clear()  # o cache de simulação é global ao processo
    yield
    st.cache_data.clear()


def _kpis(at):
    return {m.label: m.value for m in at.tabs[0].metric}


def test_dashboard_loads_with_four_tabs_and_consistent_delta_events():
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception
    assert len(at.tabs) == 4
    # mesmo codificador da simulação RTL: 28 subidas / 30 descidas com o limiar padrão
    assert _kpis(at)["Eventos Delta (UP / DOWN)"] == "28 / 30"


@needs_iverilog
def test_sim_real_matches_reference_model_and_survives_widget_changes():
    at = AppTest.from_file(APP, default_timeout=180).run()
    at.tabs[0].button[0].click().run()
    assert not at.exception and not at.error
    assert int(_kpis(at)["Total de Disparos AER"]) > 0, "regex do dashboard não casou com a saída do testbench"
    assert any("RTL ≡ modelo" in s.value for s in at.success)

    at.sidebar.slider[1].set_value(0.40).run()   # mexer em um widget não pode apagar o resultado
    assert int(_kpis(at)["Total de Disparos AER"]) > 0


def test_missing_simulator_is_reported_not_silenced(monkeypatch):
    def fake_run(*args, **kwargs):
        raise FileNotFoundError("iverilog")
    monkeypatch.setattr(subprocess, "run", fake_run)
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.tabs[0].button[0].click().run()
    assert at.error, "falha do simulador deve aparecer como erro (antes aparecia como 0 disparos)"
    assert int(_kpis(at)["Total de Disparos AER"]) == 0
