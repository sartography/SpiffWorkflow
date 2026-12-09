# Configuration file for the Sphinx documentation builder.
#
# This file only contains a selection of the most common options. For a full
# list see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# -- Path setup --------------------------------------------------------------

# If extensions (or modules to document with autodoc) are in another directory,
# add these directories to sys.path here. If the directory is relative to the
# documentation root, use os.path.abspath to make it absolute, like shown here.
#
# import os
# import sys
# sys.path.insert(0, os.path.abspath('.'))


# -- Project information -----------------------------------------------------

project = 'SpiffWorkflow'
copyright = '2024, Sartography'
author = 'Sartography'

# The full version, including alpha/beta/rc tags
release = '3.0.0'

# -- General configuration ---------------------------------------------------

# Add any Sphinx extension module names here, as strings. They can be
# extensions coming with Sphinx (named 'sphinx.ext.*') or your custom
# ones.
extensions = ['sphinx.ext.autodoc',
              'sphinx.ext.viewcode',
              'sphinx.ext.autosummary',
              'sphinx.ext.extlinks',
             ]

# Configure links to example repo
branch = 'main'
extlinks = {
    'example': (f'https://github.com/sartography/spiff-example-cli/tree/{branch}/' + '%s', '%s'),
    'bpmn': (f'https://github.com/sartography/spiff-example-cli/tree/{branch}/bpmn/tutorial/' + '%s', '%s'),
    'form': (f'https://github.com/sartography/spiff-example-cli/tree/{branch}/bpmn/tutorial/forms/' + '%s', '%s'),
    'app': (f'https://github.com/sartography/spiff-example-cli/tree/{branch}/spiff_example/' + '%s', '%s'),
}

# Add any paths that contain templates here, relative to this directory.
templates_path = ['_templates']

# List of patterns, relative to source directory, that match files and
# directories to ignore when looking for source files.
# This pattern also affects html_static_path and html_extra_path.
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']


# -- Options for HTML output -------------------------------------------------

# The theme to use for HTML and HTML Help pages.  See the documentation for
# a list of builtin themes.
#
html_theme = "spiffworks"
html_theme_path = ["_themes"]

# Add any paths that contain custom static files (such as style sheets) here,
# relative to this directory. They are copied after the builtin static files,
# so a file named "default.css" will overwrite the builtin "default.css".
#html_static_path = ['_static']

# Set the master index file.
master_doc = 'index'

# Set the fav-icon
html_favicon = 'favicon.ico'


def build_dmn_example_pack(app, exception):
    """Publish the guide runner with the same fixture files used by the tests."""
    if exception is not None or app.builder.format != 'html':
        return

    from pathlib import Path
    from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

    docs = Path(app.srcdir)
    tests = docs.parent / 'tests' / 'SpiffWorkflow'
    dmn = tests / 'dmn'
    files = {
        'COPYING': docs.parent / 'COPYING',
        'run_examples.py': docs / 'bpmn/dmn_example_pack/run_examples.py',
        'reference/pilot_cases.py': dmn / 'reference/pilot_cases.py',
        'data/business_rule_task.bpmn': tests / 'spiff/data/business_rule_task.bpmn',
        'data/business_rules.dmn': tests / 'spiff/data/dmn/business_rules.dmn',
        'data/named_services/prices.dmn': dmn / 'data/named_services/v1/prices.dmn',
        'data/named_services/catalog.json': docs / 'bpmn/dmn_example_pack/catalog.json',
        'data/null_check.dmn': docs / 'bpmn/dmn_example_pack/null_check.dmn',
    }
    for fixture in (
        'policy_pilots/cases.json', 'policy_pilots/queue.dmn', 'policy_pilots/invoice.dmn',
        'policy_pilots/fees.dmn', 'policy_pilots/desks.dmn', 'reusable_fee.dmn',
        'bounded_feel/pricing.dmn', 'legacy_spiff_table.json',
        'named_services/services.dmn', 'named_services/fees.dmn',
    ):
        files[f'data/{fixture}'] = dmn / 'data' / fixture

    guide = Path(app.builder.get_outfilename('bpmn/dmn'))
    with ZipFile(guide.with_name('dmn-examples.zip'), 'w') as archive:
        for name, source in sorted(files.items()):
            member = ZipInfo(name)
            member.compress_type = ZIP_DEFLATED
            archive.writestr(member, source.read_bytes())


def setup(app):
    app.connect('build-finished', build_dmn_example_pack)
