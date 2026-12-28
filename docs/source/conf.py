# Configuration file for the Sphinx documentation builder.
#
# For the full list of built-in configuration values, see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# -- Project information -----------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#project-information

import datetime
from importlib.metadata import metadata

# These come from setup.py, through the installed package. Run "pip install -e ." again after a version change.
package = metadata('social-interaction-cloud')

project = 'Social Interaction Cloud'
author = package['Author']
copyright = '{}, {}'.format(datetime.date.today().year, author)
version = package['Version']
release = version

# -- General configuration ---------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#general-configuration

import os
import sys
sys.path.insert(0, os.path.abspath('../../'))

extensions = [
    'sphinx.ext.autodoc',
    'sphinx.ext.viewcode',
    'sphinx.ext.githubpages',
    'sphinx.ext.napoleon',  # For Google/NumPy style docstrings
    'sphinx_togglebutton',
    'sphinx_copybutton',
]

togglebutton_hint = ""

templates_path = ['_templates']
exclude_patterns = []

language = 'en'

# -- Options for HTML output -------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#options-for-html-output

html_theme = 'sphinx_rtd_theme'
html_static_path = ['_static']

# Logo and favicon configuration
html_logo = '_static/sic_mini_logo.svg'
html_favicon = '_static/sic_mini_logo.svg'

# Theme options to show logo and project name
html_theme_options = {
    'logo_only': False,
}

# Custom CSS to make the logo smaller
html_css_files = [
    'custom.css',
]

# -- Autodoc configuration ---------------------------------------------------
autodoc_default_options = {
    'members': True,
    'member-order': 'bysource',
    'special-members': '__init__',
    'undoc-members': True,
    'exclude-members': '__weakref__'
}

# Optional packages that the build replaces by empty stand-ins, so that they do not have to be installed.
# If a new service imports another package at the top of its file, add that package here. Otherwise the build fails.
# "mcp" and "openai" are not in this list, because their stand-ins break the pages. The extra [docs] installs them.
autodoc_mock_imports = [
    'anthropic',
    'faster_whisper',
    'flask',
    'flask_socketio',
    'google',
    'huggingface_hub',
    'matplotlib',
    'mini',  # AlphaMini
    'mlx_whisper',
    'nemo',  # Sortformer
    'panda_py',  # Franka
    'pandas',
    'pyspacemouse',
    'reachy_mini',
    'requests',
    'scipy',
    'silero_vad',
    'speech_recognition',
    'torch',
    'torchaudio',
    'ultralytics',  # Object detection
    'websockets',
    'werkzeug',
    'yaml',
]

# -- Napoleon configuration --------------------------------------------------
napoleon_google_docstring = True
napoleon_numpy_docstring = True
napoleon_include_init_with_doc = True
napoleon_include_private_with_doc = True
