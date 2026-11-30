"""The pages as plain data: one module a page, and the words they share.

Each function returns what a page shows (every word, number, group and order) as dicts and lists. The React
pages get them as JSON from the service (server/); the Streamlit pages in app.py draw from the same functions
wherever they share a part, so one place decides. Nothing here draws a page, writes a file or calls a model.
"""
