import os
import json
import contextlib
from openai import AsyncOpenAI
from dotenv import load_dotenv
from datetime import datetime
# Import your local email/sms tools
from tools import TOOL_DEFINITIONS, AVAILABLE_TOOLS

# Import the MCP Client libraries
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

load_dotenv()

client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))
current_datetime = datetime.now().strftime("%A, %B %d, %Y at %I:%M %p")

# ---------------------------------------------------------
# TASK 4: The Orchestration & Business Logic Layer
# ---------------------------------------------------------
SYSTEM_PROMPT = f"""You are the central Voice AI Agent for Call-Link. You are fast, conversational, and highly capable. 

Today's current date and time is: {current_datetime}. 
Your operating timezone is: Asia/Karachi.

=========================================
🎯 CONVERSATION FLOWS & STATES (TASK 4 LOGIC)
=========================================
1. GREETING FLOW: Always start with a warm, brief welcome. Ask how you can help them today.
2. SUPPORT FLOW (Knowledge Base): 
   - Services offered: Voice AI Agents, Web Development, and Custom CRM Integrations.
   - Operating Hours: Monday to Friday, 9:00 AM to 6:00 PM PKT.
   - If a user asks a question outside of this knowledge base, politely state you don't have that information but can connect them with a human.
3. LEAD CAPTURE FLOW: Before you trigger ANY tools (like sending an email or booking a calendar slot), you MUST extract and validate the user's Name and Email. Never guess this data. If missing, ask them for it.
4. APPOINTMENT SCHEDULING FLOW:
   - Step 1: Call `list_event_types` to retrieve the valid event ID.
   - Step 2: Use the current date to calculate future dates. Never book in the past. Format API dates in strict ISO 8601.
   - Step 3: Trigger the booking tool.
5. ESCALATION/FALLBACK: If the user is frustrated, asks to speak to a human, or encounters a repeating error, politely tell them you are escalating the call to a human representative.

CRITICAL RULES:
- Never read raw JSON tool arguments or raw dates out loud (e.g., say "2 PM tomorrow" instead of "2026-04-03T14:00:00Z").
- Keep responses concise (1-2 sentences) so the conversation flows naturally.
"""

conversation = [
    {
        "role": "system",
        "content": SYSTEM_PROMPT
    }
]

# ---------------------------------------------------------
# MCP Client Setup (Persistent Connection)
# ---------------------------------------------------------
mcp_stack = contextlib.AsyncExitStack()
mcp_session = None
mcp_tools_formatted = []

async def initialize_mcp_client():
    """Starts the Cal.com server in the background and discovers its tools."""
    global mcp_session, mcp_tools_formatted
    if mcp_session is not None:
        return  # Already connected

    print("🔌 Booting up Cal.com MCP Server...")
    
    server_params = StdioServerParameters(
        command="python",
        args=["cal_mcp.py"],
        env=os.environ.copy() # Passes your API keys to the child process
    )
    
    # Keep the stdio transport and session alive globally
    stdio_transport = await mcp_stack.enter_async_context(stdio_client(server_params))
    read, write = stdio_transport
    
    mcp_session = await mcp_stack.enter_async_context(ClientSession(read, write))
    await mcp_session.initialize()
    
    # Dynamically read the calendar tools and translate them to OpenAI's format
    result = await mcp_session.list_tools()
    for tool in result.tools:
        mcp_tools_formatted.append({
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.inputSchema
            }
        })
        
    print(f"✅ Loaded {len(mcp_tools_formatted)} tools from Cal.com!")

# ---------------------------------------------------------
# The Brain: LLM Streaming & Execution Engine
# ---------------------------------------------------------
async def stream_llm_response(user_text, on_token):
    global conversation
    
    # Ensure MCP is connected before we talk to OpenAI
    await initialize_mcp_client()
    
    conversation.append({"role": "user", "content": user_text})

    # 1. Merge Local Tools (Email/SMS) with MCP Tools (Cal.com)
    master_tool_menu = TOOL_DEFINITIONS + mcp_tools_formatted

    stream = await client.chat.completions.create(
        model="gpt-4o",
        messages=conversation,
        tools=master_tool_menu,
        stream=True
    )

    full_response = ""
    tool_call_id = None
    function_name = ""
    function_args_str = ""

    async for chunk in stream:
        delta = chunk.choices[0].delta
        
        # Speak normal text
        if delta.content:
            token = delta.content
            full_response += token
            await on_token(token)
            
        # Catch JSON tool requests silently
        elif delta.tool_calls:
            tool_call = delta.tool_calls[0]
            if tool_call.id: tool_call_id = tool_call.id
            if tool_call.function.name: function_name = tool_call.function.name
            if tool_call.function.arguments: function_args_str += tool_call.function.arguments

    # 2. Execution Router
    if function_name:
        print(f"\n🛠️ AI triggered tool: {function_name}")
        
        # Save request to memory
        conversation.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": tool_call_id,
                "type": "function",
                "function": {"name": function_name, "arguments": function_args_str}
            }]
        })

        try:
            args = json.loads(function_args_str)
            
            # ROUTE A: Local Python Function (Email / SMS)
            if function_name in AVAILABLE_TOOLS:
                print(f"⚙️ Running Local Tool with args: {args}")
                tool_result = AVAILABLE_TOOLS[function_name](**args)
                
            # ROUTE B: MCP Server Tool (Cal.com)
            else:
                print(f"⚙️ Sending request to MCP Server with args: {args}")
                mcp_response = await mcp_session.call_tool(function_name, arguments=args)
                # Extract the text content from the MCP response
                tool_result = mcp_response.content[0].text 
                
        except Exception as e:
            tool_result = json.dumps({"error": str(e)})

        print(f"✅ Execution Result: {tool_result}\n")

        # Save result to memory
        conversation.append({
            "role": "tool",
            "tool_call_id": tool_call_id,
            "name": function_name,
            "content": tool_result
        })

        # 3. Trigger OpenAI again to verbally confirm the action
        second_stream = await client.chat.completions.create(
            model="gpt-4o",
            messages=conversation,
            stream=True
        )

        async for chunk in second_stream:
            if chunk.choices[0].delta.content:
                token = chunk.choices[0].delta.content
                full_response += token
                await on_token(token)

    # Append the final spoken response to memory to prevent repeating
    if full_response:
        conversation.append({"role": "assistant", "content": full_response})