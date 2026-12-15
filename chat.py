#!/usr/bin/env python3
"""Interactive client. Each run uses a fresh stateful session."""
import argparse
from harness_runtime import load_config, make_client, new_session, invoke

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='agentcore_config.json')
    args = parser.parse_args()
    config = load_config(args.config)
    client, session = make_client(config), new_session()
    print('Connected. Use fictional data only. Type quit to exit.')
    while True:
        try:
            message = input('you> ').strip()
        except (EOFError, KeyboardInterrupt):
            break
        if message.lower() in ('quit','exit'): break
        if not message: continue
        try:
            result = invoke(client, config, session, message)
        except Exception:
            print('Harness request failed; a ticket write may have occurred. Verify the database before retrying.')
            return 1
        for tool in result.tool_calls: print(f'[tool call] {tool}')
        print(f'bot> {result.text}\n')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
