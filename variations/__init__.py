import os
from pathlib import Path

try: # Sphinx >= 7.2
    from sphinx.util.display import status_iterator
except ImportError:
    from sphinx.util import status_iterator
from sphinx.util.osutil import os_path
import sphinx.builders.html
import sphinx.directives.other
import sphinx.addnodes
import sphinx.util.build_phase

import docutils.nodes
import docutils.io

from ._version import __version__

class VariationNode(docutils.nodes.Element):
    """
    Node that is used to differentate from a regular `only` node.
    It inherits from the same class that `only` does, which is also empty,
    so *in theory* changing one of those node's __class__ to this shouldn't
    have any ill effect.
    """


class OnlyVariationDirective(sphinx.directives.other.Only):
    """
    A simple directive that overrides the directive for `only`, but basically
    retains the same functionality.
    """

    def run(self):
        """
        Checks if the tag is in the list of doc variations. If it is, turn it
        into a `VariationNode`
        """
        nodes = super().run()
        if nodes and (self.arguments[0] in [var[0] for var in self.config.variations]):
            nodes[0].__class__ = VariationNode

        return nodes


try:
    from readthedocs_ext.readthedocs import ReadtheDocsBuilder
    builder_base = ReadtheDocsBuilder
except ImportError:
    builder_base = sphinx.builders.html.StandaloneHTMLBuilder

class HTMLVariationBuilder(builder_base):
    """
    Outputs multiple variations of the documentation, with differing variations
    enabled/disabled.
    """

    def __init__(self, app, env=None):
        try: # Sphinx >= 7.2
            super().__init__(app, env)
        except TypeError:
            super().__init__(app)

        self.current_variation = self.config.variations[0]

    def get_output_path(self, page_name, /):
        """
        Same as super()'s, but adds in the current variation as an
        intermediate directory.  Used in Sphinx >= 9.
        """
        return Path(self.outdir,
                    self.current_variation[0],
                    os_path(page_name) + self.out_suffix)

    def get_outfilename(self, pagename):
        """
        Same as super()'s, but adds in the current variation as an
        intermediate directory.  Used in Sphinx < 9.
        """
        return os.path.join(self.outdir,
                            self.current_variation[0],
                            os_path(pagename) + self.out_suffix)

    def get_target_uri(self, docname, typ=None):
        """
        Same as super()'s, but adds in the current variation as an
        intermediate directory.
        """
        return self.current_variation[0] + '/' + docname + self.link_suffix

    def _set_phase(self, phase):
        """
        Set the build phase, tolerating Sphinx >= 9 where ``app.phase`` is a
        read-only property managed internally by Sphinx.
        """
        try:
            self.app.phase = phase
        except AttributeError:
            pass

    def _write_serial(self, docnames):
        """
        Loops through each variation, which causes each docname to be
        written multiple times depending on which is active.
        """
        for docname in status_iterator(docnames, 'writing output... ',
                                       "darkgreen", len(docnames),
                                       self.app.verbosity):
            for variation in self.config.variations:
                self.current_variation = variation

                self._set_phase(sphinx.util.build_phase.BuildPhase.RESOLVING)
                doctree = self.env.get_and_resolve_doctree(docname, self)
                self._set_phase(sphinx.util.build_phase.BuildPhase.WRITING)
                self.write_doc_serialized(docname, doctree)
                self.write_doc(docname, doctree)

    def _write_parallel(self, docnames, nproc):
        """
        Run one full parallel pass per variation. ``super()._write_parallel``
        calls ``tasks.join()`` before returning, so ``self.current_variation``
        is guaranteed to be stable for the duration of each pass — both for
        the main process (which calls ``write_doc_serialized``) and for the
        forked workers (which inherit it at fork time).
        """
        for variation in self.config.variations:
            self.current_variation = variation
            super()._write_parallel(docnames, nproc)

    def gen_additional_pages(self):
        """Make sure any other files are written to the correct place as well."""

        for variation in self.config.variations:
            self.current_variation = variation

            for pagelist in self.app.emit('html-collect-pages'):
                for pagename, context, template in pagelist:
                    self.handle_page(pagename, context, template)

            # additional pages from conf.py
            for pagename, template in self.config.html_additional_pages.items():
                self.handle_page(pagename, {}, template)

            # the search page
            if self.search:
                self.handle_page('search', {}, 'search.html')

            # the opensearch xml file
            if self.config.html_use_opensearch and self.search:
                fn = os.path.join(self.outdir, '_static', 'opensearch.xml')
                self.handle_page('opensearch', {}, 'opensearch.xml',
                                 outfilename=fn)

    def write_genindex(self):
        for variation in self.config.variations:
            self.current_variation = variation
            super().write_genindex()

    def update_page_context(self, pagename, templatename, ctx, event_arg):
        """Give templates information on the current variation."""
        ctx['currentvariation'] = self.current_variation
        ctx['variations'] = self.config.variations

        if self.current_variation and 'theme_canonical_url' in ctx:
            ctx['theme_canonical_url'] += self.current_variation[0] + '/'


def visit_variation_node(self, node):
    """Skip the node if it's not the current variation, otherwise noop."""
    if self.builder.current_variation[0] != node['expr']:
        raise docutils.nodes.SkipNode

def depart_variation_node(self, node):
    pass

def normalize_variations(app, config):
    """
    Allow ``variations`` to be given as a list of plain strings (as happens
    when overridden on the command line, e.g. ``-D variations=python``, which
    Sphinx parses into ``['python']``).  Each string is expanded into a
    ``(name, name)`` tuple so the rest of the extension can rely on indexing
    ``variation[0]``/``variation[1]``.
    """
    config.variations = [
        var if isinstance(var, (tuple, list)) else (var, var)
        for var in config.variations
    ]


def builder_inited(app):
    """
    This is the earliest event hook possible, hopefully adding stuff here
    doesn't screw anything up. We only want our stuff to run when we're using
    the regular old HTML builder.
    """
    if app.builder.name in ['html', 'readthedocs']:
        app.add_node(VariationNode,
                     html=(visit_variation_node, depart_variation_node))
        app.add_directive('only', OnlyVariationDirective, override=True)

def setup(app):
    app.add_config_value('variations', [], 'env')
    app.add_builder(HTMLVariationBuilder, override=True)

    app.connect('config-inited', normalize_variations)
    app.connect('builder-inited', builder_inited)

    return {
        'version': '0.1',
        'parallel_read_safe': True,
        'parallel_write_safe': True,
    }
