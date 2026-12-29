"""Usage: python -m app.manage "Firm Name"  -> creates a firm and prints its API keys once."""
import sys

from .auth import create_firm
from .db import connect, init_db, write_tx

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    init_db()
    connection = connect()
    with write_tx(connection):
        new_keys = create_firm(connection, sys.argv[1])
    connection.close()
    for role_name, api_key in new_keys.items():
        print(f"{role_name}: {api_key}")
