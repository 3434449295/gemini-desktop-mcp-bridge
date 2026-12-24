"""A local, read-only MCP server. No network, filesystem, or shell tools."""
from mcp.server.fastmcp import FastMCP

server = FastMCP("arithmetic")


@server.tool()
def multiply(a: int, b: int) -> int:
    """Return the product of two integers."""
    return a * b


if __name__ == "__main__":
    server.run(transport="stdio")
