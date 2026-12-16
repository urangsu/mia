import unittest
from pathlib import Path

class CarouselTests(unittest.TestCase):
    def test_spot_and_china_lead_and_duplicate_quotes_collapse(self):
        from report_presentation import metal_sections
        rows=[[{'text':name},{'text':'12 USD/t'},{'text':'2026.10.26'}] for name in
              ('배터리급 황산니켈','코발트 현물','구리 현물','중국 코발트 메탈','전지급 탄산리튬','망간','니켈 현물','블랙매스','니켈 현물')]
        groups=metal_sections({'rows':rows})
        self.assertEqual([r[0]['text'] for r in groups[0]['rows']],['니켈','코발트','탄산리튬','망간','구리'])
        self.assertIn('중국 코발트 메탈',groups[0]['rows'][1][0]['detail'])
        self.assertEqual(len(groups[1]['rows']),1)
        self.assertIn('배터리급 황산니켈',str(groups[2]))

    def test_same_rank_preserves_source_order_before_grouping(self):
        from report_presentation import order_metal_rows
        rows=[[{'text':name}] for name in ('니켈 A','니켈 B','코발트','탄산리튬','망간','Payable')]
        self.assertEqual([r[0]['text'] for r in order_metal_rows(rows)][:4],['니켈 A','니켈 B','코발트','탄산리튬'])
    def test_requested_two_row_order(self):
        from report_presentation import order_metal_rows
        rows=[[{'text':name}] for name in ('구리','망간','블랙매스','탄산리튬','니켈','코발트')]
        self.assertEqual([r[0]['text'] for r in order_metal_rows(rows)],['니켈','코발트','탄산리튬','망간','구리','블랙매스'])
    def test_circular_metal_marks_and_white_cards(self):
        from report_presentation import html_tables
        from test_report_presentation import sample_context
        metals=next(t for t in html_tables(sample_context()) if t['kind']=='metals')
        self.assertEqual(metals['rows'][0][0].get('metal_mark'),'LC')
        template=Path(__file__).with_name('report_template.html').read_text()
        self.assertIn('class="metal-mark"',template)
        css=Path(__file__).with_name('report_dashboard.css').read_text()
        self.assertIn('.metal-list .numeric',css)
    def test_metal_priority_keeps_payables_after_primary_metals(self):
        from report_presentation import metal_priority
        names=['NCM Ni Payable','망간','전지급 탄산리튬','코발트','니켈','구리']
        self.assertEqual(sorted(names,key=metal_priority),['니켈','코발트','전지급 탄산리튬','망간','구리','NCM Ni Payable'])

    def test_rates_precede_market_and_stocks_and_metals_use_a_responsive_grid(self):
        template=Path(__file__).with_name('report_template.html').read_text()
        self.assertLess(template.index('aria-label="금리"'),template.index("for table in tables if table.kind in ('market','caps')"))
        self.assertIn('id="metal-grid"',template)
        self.assertNotIn('저장된 수익률',template)
        self.assertNotIn('data-rail-step',template)
        css=Path(__file__).with_name('report_dashboard.css').read_text()
        self.assertIn('#metal-grid>section',css)

    def test_equal_grid_and_chart_only_merge_for_identical_contract_and_value(self):
        from report_presentation import html_tables
        from test_report_presentation import sample_context, replace
        c=sample_context()
        def quote(mode,source,value=12):
            return ('블랙매스 NCM','2026-09-01',value,'$/tonne',mode,source,'MB-BMS-TEST','블랙매스','NCM · FMB · $/tonne · '+mode)
        rows=[quote('Unspecified','Chart'),quote('Actual','AG Grid'),quote('Forecast','Chart'),quote('Unspecified','Chart',12.001)]
        tables=dict(c.tables)
        tables['보고용_금속시세']=[tables['보고용_금속시세'][0],*rows]
        tables['보고용_종합']=[tables['보고용_종합'][0],*(('금속',*r[:6]) for r in rows)]
        for t in html_tables(replace(c,tables=tables)):
            if t['kind'] in ('metals','overview'):
                self.assertEqual(len(t['rows']),3)
                if t['kind']=='metals':
                    self.assertIn('57일',t['rows'][0][-1]['note'])
