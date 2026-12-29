"""Isolated dashboard smoke test. Uses no deployment data or network providers."""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright

src = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as folder:
    root=Path(folder)/'测试项目'
    for sub in ['scripts','config','memory','src/dotbot']:
        (root/sub).mkdir(parents=True)
    for name in ['scripts/admin.py','scripts/admin.html','scripts/init.py','config/settings.example.json',
                 'personality.example.md','src/dotbot/live.py','src/dotbot/usage.py','src/dotbot/config.py','src/dotbot/__init__.py']:
        shutil.copyfile(src/name,root/name)
    subprocess.run([sys.executable,'scripts/init.py'],check=True,cwd=root)
    (root/'config/settings.json').write_text('{"allowed_groups":["DEMO_A","DEMO_B"]}',encoding='utf8')
    db=sqlite3.connect(root/'memory/dot.sqlite3')
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE model_calls(g TEXT,day TEXT,n INTEGER)')
    day=datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    db.executemany('INSERT INTO model_calls VALUES(?,?,?)',[('DEMO_A',day,53),('DEMO_B',day,40),('DEMO_C',day,45)])
    db.commit()
    command=[sys.executable,'-I','scripts/admin.py','--no-browser']
    proc=subprocess.Popen(command,cwd=root,stdout=subprocess.PIPE)
    try:
        assert proc.stdout.readline()
        again=subprocess.run(command,cwd=root,capture_output=True,timeout=5,check=True)
        assert proc.poll() is None
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('DOT_TEST_CHROMIUM'))
            p=browser.new_page(viewport={'width':1390,'height':1000})
            p.set_default_timeout(5000)
            p.goto('http://127.0.0.1:18763/')
            p.wait_for_selector('.gauge.low')
            assert p.locator('.gauge.low').count()==2
            assert '已撤销' in p.inner_text('#meters')
            assert '138' in p.inner_text('#meters')
            def change(where,group,value):
                item=p.locator(where+' .identity[data-group="'+group+'"]')
                item.locator('button').click()
                p.fill('#aliasInput',value)
                p.click('#aliasSave')
                p.wait_for_selector('#aliasDialog',state='hidden')
            change('#meters','DEMO_A','学习群 📚')
            change('#cards','DEMO_B','学习群 📚')
            assert p.locator('#meters h3').all_text_contents().count('学习群 📚')==2
            for scope in ['#meters','#cards']:
                tags=p.locator(scope+' .tag').all_text_contents()
                assert len(set(tags))==len(tags)
            change('#cards','DEMO_A','<img src=x onerror=alert(1)>')
            assert not p.locator('.identity img').count()
            assert '<img' in p.inner_text('#meters')
            change('#cards','DEMO_A','朋友群')
            p.reload()
            p.locator('#cards h3').filter(has_text='朋友群').wait_for()
            p.locator('#meters h3').filter(has_text='朋友群').wait_for()
            p.locator('#meters .identity[data-group="DEMO_A"] summary').click()
            assert 'DEMO_A' in p.inner_text('#meters')
            p.locator('#meters .identity[data-group="DEMO_A"] summary').click()
            p.wait_for_selector('#persona')
            p.wait_for_selector('#persona')
            if os.getenv('DOT_TEST_PREVIEW'):
                p.screenshot(path=os.environ['DOT_TEST_PREVIEW'])
            p.click('#mailStatus')
            p.fill('#mailGroup','7')
            p.fill('#persona','draft')
            p.fill('#max_context_days','5')
            db.execute("UPDATE model_calls SET n=54 WHERE g='DEMO_A'")
            db.commit()
            p.locator('#meters').filter(has_text='139').wait_for(timeout=20000)
            assert p.input_value('#persona')=='draft'
            assert p.input_value('#max_context_days')=='5'
            assert p.input_value('#mailGroup')=='7'
            p.click('#saveMail')
            p.locator('#mailNote').filter(has_text='已保存').wait_for()
            p.click('#usageReload')
            p.set_viewport_size({'width':375,'height':812})
            assert p.evaluate('document.documentElement.scrollWidth')<=375
            assert '朋友群' in p.inner_text('#meters')
            change('#meters','DEMO_A','窄屏备注 🐾')
            assert '窄屏备注' in p.inner_text('#cards')
            p.locator('#cards .identity[data-group="DEMO_A"] button').click()
            p.click('#aliasClear')
            p.wait_for_selector('#aliasDialog',state='hidden')
            assert '窄屏备注' not in p.inner_text('#meters')
            assert p.evaluate('document.documentElement.scrollWidth')<=375
            browser.close()
            print('Usage UI / auto refresh / drafts / duplicate launch OK')
    finally:
        db.close()
        proc.terminate()
        proc.wait(timeout=5)
