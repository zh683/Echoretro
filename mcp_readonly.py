"""Requires the optional official MCP Python SDK. No write tools."""
import os
from mcp.server.fastmcp import FastMCP
from agent_worker import post
mcp=FastMCP('EchoRetro Published Knowledge')
port=int(os.getenv('ECHO_PORT','8765'))
if not 1<=port<=65535:raise SystemExit('ECHO_PORT 无效')
credential=os.environ['ECHO_KB_READ_KEY']
@mcp.tool()
def search_published_rules(scope:str)->dict:
    """Return only currently eligible, reviewed rules for this project's exact applicability scope."""
    if not scope.strip() or len(scope)>120:raise ValueError('适用范围无效')
    try:return post(f'http://127.0.0.1:{port}/api/v1/kb_search',{'scope':scope.strip()},credential)
    except (ValueError,OSError,TimeoutError):raise ValueError('知识服务不可用或令牌无效') from None
if __name__=='__main__':mcp.run(transport='stdio')
