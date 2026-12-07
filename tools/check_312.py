"""Run real regression tests against temporary databases; never use inventory.db."""
from pathlib import Path
import argparse
import importlib.util
import json
import os
import platform
import sys
import time
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')


class QtTestResult(unittest.TextTestResult):
    def startTest(self, test):
        # unittest has no Qt event loop. Honour deleteLater() from the previous
        # test before constructing another window and restyling the application.
        # Otherwise closed test windows accumulate and make later UI tests slow.
        core = sys.modules.get('PySide6.QtCore')
        if core is not None and core.QCoreApplication.instance() is not None:
            core.QCoreApplication.sendPostedEvents(None, core.QEvent.Type.DeferredDelete)
        super().startTest(test)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--accounts-only',action='store_true')
    parser.add_argument('--postgres',action='store_true',help='Бапталған PostgreSQL-де оқшау тест схемаларын тексеру')
    args=parser.parse_args()
    if args.postgres:
        from inventory_app.database_config import load_database_config
        config=load_database_config(ROOT,require_postgres=True)
        if config.managed_local:
            from tools.local_postgres import ensure_running
            ensure_running()
            os.environ['AIU_TEST_LOCAL_POSTGRES']='1'
        os.environ['AIU_TEST_POSTGRES_URL']=config.dsn
    pattern='test_accounts*.py' if args.accounts_only else 'test_*.py'
    suite=unittest.defaultTestLoader.discover(str(ROOT/'tests'),pattern=pattern)
    result=unittest.TextTestRunner(verbosity=2,resultclass=QtTestResult).run(suite)
    data={'version':'3.1.2','checked_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'python':sys.version,'platform':platform.platform(),'tests_run':result.testsRun,
        'passed':result.testsRun-len(result.failures)-len(result.errors)-len(result.skipped),
        'failures':len(result.failures),'errors':len(result.errors),
        'skipped':[{'test':str(t),'reason':r} for t,r in result.skipped],
        'qt_available':importlib.util.find_spec('PySide6') is not None,
        'postgres_integration_enabled':bool(os.environ.get('AIU_TEST_POSTGRES_URL') or os.environ.get('AIU_TEST_POSTGRES_DSN')),
        'local_postgres_checks_enabled':os.environ.get('AIU_TEST_LOCAL_POSTGRES')=='1',
        'notes':['No production/user database is used by these tests.',
                 'SMTP uses test doubles; no real provider or mailbox delivery was verified.',
                 'Skipped cases are NOT passes. Actual Windows UI/DPAPI require Windows.']}
    (ROOT/'docs').mkdir(exist_ok=True)
    out=ROOT/'docs'/('accounts_312_results.json' if args.accounts_only else 'test_312_results.json')
    out.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
    print('\nRESULTS:',out);print('PASSED:',data['passed'],'SKIPPED:',len(data['skipped']),flush=True)
    return 0 if result.wasSuccessful() else 1
if __name__=='__main__':raise SystemExit(main())
