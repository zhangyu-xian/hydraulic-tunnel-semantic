"""Windows / macOS / Linux local launcher."""
import argparse
import socket
import threading
import webbrowser
import uvicorn
from backend.main import create_app

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',default=8765,type=int)
    parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args()
    app=create_app()
    # 先绑定本机端口，再打开浏览器，避免端口冲突时跳到另一个应用。
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',args.port))
        url=f'http://127.0.0.1:{sock.getsockname()[1]}'
        print('Hy_tunnel is available at',url,flush=True)
        if not args.no_browser:
            threading.Timer(1.1,webbrowser.open,args=(url,)).start()
        uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=args.port)).run(sockets=[sock])
