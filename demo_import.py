"""Import the approved-source example into the plan review inbox. No approval or publish."""
import argparse
from getpass import getpass
from pathlib import Path
from agent_worker import post
import os

p=argparse.ArgumentParser()
p.add_argument('--port',type=int,default=8765)
a=p.parse_args()
key=os.environ.get('ECHO_EDITOR_KEY') or getpass('请粘贴服务终端中的 editor 密钥：')
source=(Path(__file__).resolve().parent/'examples'/'guide-demo-excerpt.txt').read_text(encoding='utf-8')
r=post(f'http://127.0.0.1:{a.port}/api/v1/import_plan',{'title':'书店与展厅 · 导览联动演示','source':source},key)
print('示例已送入方案审批；请打开工作台审批。')
