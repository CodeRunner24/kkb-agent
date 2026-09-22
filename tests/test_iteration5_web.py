import json
from dataclasses import replace

import pandas as pd
import pytest

from kkb_agent.agents import engine, iteration5, web_evidence
from kkb_agent.agents.schemas import RunResult
from kkb_agent.agents.session import Session
from kkb_agent.llm_client import Reply, ToolCall
from kkb_agent.tools import TOOLS, Workspace
from kkb_agent.tools.base import Result, Source, ToolError, ToolOutput
from kkb_agent.tools.bddk_live import HOME, MonthlyArgs, parse_report, selected_period, read_monthly
from kkb_agent.tools.web import WebSearchArgs, adaptive_search

QUESTION = HOME + ' bu siteye göre Nakit Değerler toplamı kaç TL?'


def payload():
    return {'success': True, 'Json': {'caption': 'Bilanço (milyon TL), Dönem:2026/6',
            'colNames': ['', '', '', 'BasitFont', 'TP', 'YP', 'Toplam'],
            'data': {'rows': [{'cell': ['Sektör', 1, 'Nakit Değerler', '', 75001, 453046, 528047]}]}}}


def monthly_result():
    output = parse_report(payload(), MonthlyArgs(indicator='Nakit Değerler'), 2026, 6)
    return Result('R2', 'read_bddk_monthly', 'Web URL Agent Tool', {}, 0, output)


def state(answer, result=None, question=QUESTION):
    run = RunResult(question=question, iteration=engine.ITERATIONS[5], thinking=False)
    run.answer = answer
    run.workspace.results = [result or monthly_result()]
    return run


@pytest.mark.parametrize('change', ['period', 'unit', 'sector', 'indicator', 'column', 'empty'])
def test_report_rejects_wrong_dimensions(change):
    p = payload()
    if change == 'period':
        p['Json']['caption'] = 'Bilanço (milyon TL), Dönem:2026/5'
    elif change == 'unit':
        p['Json']['caption'] = 'Bilanço (USD), Dönem:2026/6'
    elif change == 'column':
        p['Json']['colNames'][-1] = 'Other'
    elif change == 'empty':
        p['Json']['data']['rows'] = []
    else:
        p['Json']['data']['rows'][0]['cell'][0 if change == 'sector' else 2] = 'Other'
    with pytest.raises(ToolError):
        parse_report(p, MonthlyArgs(indicator='Nakit Değerler'), 2026, 6)


def test_selected_period_never_guesses_latest():
    html = '<select id="yil"><option selected value="2026">2026</option></select>'
    html += '<select name="ay"><option selected value="6">Haziran</option><option value="12">Aralık</option></select>'
    assert selected_period(html) == (2026, 6)
    with pytest.raises(ToolError):
        selected_period('<select id="yil"><option value="2026">2026</option></select>')
    assert selected_period(html.replace('id="yil"', 'id="ddlYil" name="YilViewModel.GuncelYil"')
                           .replace('name="ay"', 'id="ddlAy" name="AyViewModel.GuncelAy"')) == (2026, 6)


@pytest.mark.parametrize('answer,verified', [
    ('2026-06: Nakit Değerler 528.047 milyon TL [R2]', True),
    ('2026-06: Nakit Değerler 528.047.000.000 TL [R2]', True),
    ('Nakit Değerler **528.047** [R2] milyon TL', True),
    ('Nakit Değerler 528.047 TL [R2]', False),
    ('Nakit Değerler -528.047 milyon TL [R2]', False),
    ('Nakit Değerler 528.047 milyon TL [R9]', False),
    ('Nakit Değerler 528.047 milyon TL', False),
    ('2026-05: Nakit Değerler 528.047 milyon TL [R2]', False),
])
def test_bound_number_verification(answer, verified):
    checks, issues = web_evidence.check(state(answer))
    assert len(checks) == 1
    assert checks[0].verified == verified
    assert bool(issues) != verified


def test_requested_month_is_checked_in_turkish():
    checks, issues = web_evidence.check(state('528.047 milyon TL [R2]', question=QUESTION + ' Mayıs 2026'))
    assert not checks[0].verified and any('dönem' in p for p in issues)


@pytest.mark.parametrize('suffix', ['Mevduat bankaları için', 'YP sütunu; toplam değil'])
def test_requested_sector_is_checked(suffix):
    if 'YP' in suffix:
        question = QUESTION.replace('toplamı', 'YP')
    else:
        question = QUESTION + suffix
    checks, issues = web_evidence.check(state('528.047 milyon TL [R2]', question=question))
    assert not checks[0].verified and issues


def test_hybrid_lakehouse_number_keeps_its_cited_evidence():
    result = Result('R2', 'get_series', 'Lakehouse Tool', {}, 0,
                    ToolOutput('Local', pd.DataFrame({'value': [12000]})))
    checks, issues = web_evidence.check(state('12.000 TL [R2]', result,
                                               question='https://example.com ile kredileri karşılaştır'))
    assert checks[0].verified and not issues


def test_daily_value_is_not_monthly_evidence_or_protected_number():
    daily = Result('R2', 'read_url', 'Web URL Agent Tool', {}, 0,
                   ToolOutput('Günlük bülten', pd.DataFrame({'value': [591198.32]}),
                              sources=[Source('BDDK', url='https://www.bddk.org.tr/BultenGunluk')]))
    checks, issues = web_evidence.check(state('591.198,32 milyon TL [R2]', daily))
    assert not checks[0].verified and any('Aylık' in p for p in issues)
    assert iteration5.lost_verified(checks, []) == []


def test_guard_preserves_verified_fact_across_unit_conversion_but_not_deletion():
    before, _ = web_evidence.check(state('528.047 milyon TL [R2]'))
    after, _ = web_evidence.check(state('528.047.000.000 TL [R2]'))
    assert iteration5.lost_verified(before, after, {'R2'}) == []
    assert iteration5.lost_verified(before, [], {'R2'}) == ['528.047']


def test_successful_search_uses_fallback():
    seen = []
    class Search:
        def __init__(self, **kwargs):
            pass
        def text(self, query, **kwargs):
            seen.append(kwargs['backend'])
            if kwargs['backend'] == 'duckduckgo':
                raise RuntimeError('429 rate limit')
            return [{'title': 'BDDK', 'href': HOME, 'body': 'bülten'}]
    result = adaptive_search(WebSearchArgs(query='BDDK'), Workspace(), Search)
    assert seen == ['duckduckgo', 'bing']
    assert result.extra['search_attempts'][0]['status'] == 'rate_limit'
    assert result.table.iloc[0]['url'] == HOME


def test_search_failure_budget_and_no_identical_retry():
    seen = []
    class Search:
        def __init__(self, **kwargs):
            pass
        def text(self, query, **kwargs):
            seen.append(query)
            raise TimeoutError('secret-proxy-user:password timeout')
    workspace = Workspace()
    for query in ['BDDK', 'BDDK', 'BDDK nakit', 'BDDK aylık']:
        with pytest.raises(ToolError) as error:
            adaptive_search(WebSearchArgs(query=query), workspace, Search)
        assert 'password' not in str(error.value)
    assert len(seen) == 4
    assert all(a['status'] == 'timeout' for a in workspace.search_attempts)


def reply(text='', calls=()):
    return Reply(text, '', [ToolCall(f'c{i}', name, json.dumps(args))
                           for i, (name, args) in enumerate(calls)], 0.1)


def test_direct_url_then_monthly_tool_and_memory(monkeypatch):
    seen = []
    monkeypatch.setitem(TOOLS, 'read_url', replace(TOOLS['read_url'], run=lambda a, w:
        ToolOutput('Form', sources=[Source('BDDK', url=HOME)], untrusted=True)))
    monkeypatch.setitem(TOOLS, 'read_bddk_monthly', replace(TOOLS['read_bddk_monthly'], run=lambda a, w:
        monthly_result().output))
    replies = iter([reply(calls=[('read_bddk_monthly', {'indicator': 'Nakit Değerler'})]),
                    reply('2026-06: Nakit Değerler toplamı 528.047.000.000 TL [R2]')])
    def chat(messages, **kwargs):
        seen.append(messages)
        return next(replies)
    monkeypatch.setattr(engine, 'CHAT', chat)
    session = Session()
    result = engine.run(QUESTION, iteration=5, session=session)
    assert result.error is None
    assert result.execution['route'] == 'direct'
    assert [r.tool for r in result.workspace.results] == ['read_url', 'read_bddk_monthly']
    assert seen[0][-1]['role'] == 'tool' and '[R1]' in seen[0][-1]['content']
    assert result.execution['revision'] == 'not_needed'
    assert result.verified_ratio == 1 and result.main_result_id == 'R2'
    assert session.tables[0].output.extra['evidence_context']['frequency'] == 'monthly'


def test_failed_repair_cannot_publish_daily_answer_or_remember_it(monkeypatch):
    monkeypatch.setitem(TOOLS, 'read_url', replace(TOOLS['read_url'], run=lambda a, w:
        ToolOutput('Günlük 591198.32', pd.DataFrame({'value': [591198.32]}),
                   sources=[Source('BDDK', url='https://www.bddk.org.tr/BultenGunluk')], untrusted=True)))
    monkeypatch.setattr(engine, 'CHAT', lambda *a, **k: reply('591.198,32 milyon TL [R1]'))
    session = Session()
    result = engine.run(QUESTION, iteration=5, session=session)
    assert result.error is None
    assert result.execution['evidence_blocked']
    assert 'doğrulanamadı' in result.answer and '591' not in result.answer
    assert not result.number_checks and not session.tables and not session.known
    assert result.main_result_id is None


def test_repair_can_remove_contextually_wrong_number(monkeypatch):
    monkeypatch.setitem(TOOLS, 'read_url', replace(TOOLS['read_url'], run=lambda a, w:
        ToolOutput('Form', sources=[Source('BDDK', url=HOME)], untrusted=True)))
    answers = iter([reply('591.198,32 milyon TL [R1]'), reply('Aylık bültendeki değer doğrulanamadı.')])
    monkeypatch.setattr(engine, 'CHAT', lambda *a, **k: next(answers))
    result = engine.run(QUESTION, iteration=5)
    assert result.error is None
    assert result.execution['revision'] == 'accepted'
    assert not result.execution['lost_verified_numbers']


def test_monthly_http_request_is_read_only_bounded_and_checks_response(monkeypatch):
    from kkb_agent.tools import web, bddk_live
    seen = []
    class Response:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def iter_content(self, size): yield json.dumps(payload()).encode()
    monkeypatch.setattr(web, 'check_public_url', lambda u: u)
    monkeypatch.setattr(bddk_live.requests, 'post', lambda u, **kwargs: seen.append((u, kwargs)) or Response())
    output = read_monthly(MonthlyArgs(year=2026, month=6, indicator='Nakit Değerler'), Workspace())
    assert output.table.iloc[0]['value'] == 528047
    assert seen[0][1]['allow_redirects'] is False
    assert ('ay', '6') in seen[0][1]['data']



def test_monthly_request_goes_through_the_browser_when_the_site_drops_the_connection(monkeypatch):
    """bddk.org.tr drops plain TLS connections from some networks; the same form then goes from a browser page."""
    from kkb_agent.tools import web, bddk_live, documents
    def refused(url, **kwargs):
        raise bddk_live.requests.exceptions.SSLError('UNEXPECTED_EOF_WHILE_READING')
    seen = []
    monkeypatch.setattr(web, 'check_public_url', lambda u: u)
    monkeypatch.setattr(bddk_live.requests, 'post', refused)
    monkeypatch.setattr(documents, 'browser_post', lambda url, form, allow, page_url:
                        seen.append((url, form, page_url)) or json.dumps(payload()).encode())
    output = read_monthly(MonthlyArgs(year=2026, month=6, indicator='Nakit Değerler'), Workspace())
    assert output.table.iloc[0]['value'] == 528047
    assert seen[0][2] == HOME and ('ay', '6') in seen[0][1]


def test_a_failed_browser_fallback_is_a_tool_error_not_a_crash(monkeypatch):
    from kkb_agent.tools import web, bddk_live, documents
    def refused(*args, **kwargs):
        raise bddk_live.requests.exceptions.SSLError('EOF')
    def no_browser(*args):
        raise RuntimeError('Tarayıcı açılamadı')
    monkeypatch.setattr(web, 'check_public_url', lambda u: u)
    monkeypatch.setattr(bddk_live.requests, 'post', refused)
    monkeypatch.setattr(documents, 'browser_post', no_browser)
    with pytest.raises(ToolError, match='tarayıcıyla da'):
        read_monthly(MonthlyArgs(year=2026, month=6, indicator='Nakit Değerler'), Workspace())

@pytest.mark.live
def test_live_monthly_report():
    output = read_monthly(MonthlyArgs(indicator='Nakit Değerler'), Workspace())
    assert output.extra['evidence_context']['frequency'] == 'monthly'
    assert output.table['value'].notna().all()
