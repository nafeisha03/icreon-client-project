"""The service behind the React pages.

    python -m server            then open http://127.0.0.1:8760

It signs a person in, checks on every request what that person may see (dashboard/access.py, as the Streamlit
dashboard does), and hands each page its data as JSON from dashboard/views. It also serves the built pages
(web/dist). It listens on this computer only.

Nothing here decides a stage, a step, an order or a word of a page: the rules are in calder_abm/, the pages'
words and numbers in dashboard/views/. The plan for the pages still to come is docs/react-plan.md.
"""
