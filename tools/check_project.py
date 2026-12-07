"""All tests, with skipped GUI/Windows cases listed separately."""
from pathlib import Path
import sys,unittest,importlib.util,json,platform,time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
if __name__=='__main__':
    suite=unittest.defaultTestLoader.discover(str(ROOT/'tests'),pattern='test_*.py')
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    data={'checked_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'python':sys.version,'platform':platform.platform(),
          'tests_run':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
          'skipped':[{'test':str(t),'reason':r} for t,r in result.skipped],
          'passed':result.testsRun-len(result.errors)-len(result.failures)-len(result.skipped),
          'qt_available':importlib.util.find_spec('PySide6') is not None,
          'notes':'Only executed tests count as passed. SMTP is tested with mocks, NOT a real provider. Windows DPAPI is only executed on Windows.'}
    (ROOT/'docs').mkdir(exist_ok=True)
    (ROOT/'docs'/'v3_1_test_results.json').write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
    sys.exit(0 if result.wasSuccessful() else 1)
