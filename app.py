"""Start the WH40K rules assistant GUI in your browser (local only).

    python app.py                 # opens http://127.0.0.1:7860
    python app.py --port 7870 --no-browser
"""
from wh40k.ui.app import main

if __name__ == "__main__":
    main()
