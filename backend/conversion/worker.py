"""每次核验或转换使用独立解释器，避免不同任务共享 IfcOpenShell 全局注册表。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent/'engine'))
from convert_ifc43_to_ifc44 import Config, convert

if __name__ == '__main__':
    # 只接受父进程在临时目录生成的配置，绝不直接执行上传的 project.json。
    values = json.loads(Path('task.json').read_text('utf8'))
    for key in values:
        if key.endswith(('_json','_ifc')):
            values[key] = Path(values[key]).resolve()
    convert(Config(**values), check_only=sys.argv[1]=='check')
