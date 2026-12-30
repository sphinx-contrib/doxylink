import datetime
import glob
import os
import os.path
import subprocess
import textwrap
import time
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from requests.structures import CaseInsensitiveDict
from testfixtures import LogCapture

from sphinxcontrib.doxylink import doxylink


DUPLICATE_FILENAMES_IN_DIFFERENT_DIRS = textwrap.dedent("""\
    <?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
    <tagfile>
        <compound kind="file">
            <name>adc.c</name>
            <path>src/bsp/drv</path>
            <filename>bsp_drv_adc_8c.html</filename>
            <member kind="function">
                <type>int</type>
                <name>adc_read</name>
                <anchorfile>bsp_drv_adc_8c.html</anchorfile>
                <anchor>a1</anchor>
                <arglist>()</arglist>
            </member>
        </compound>
        <compound kind="file">
            <name>adc.c</name>
            <path>src/hal/peripheral</path>
            <filename>hal_peripheral_adc_8c.html</filename>
            <member kind="function">
                <type>int</type>
                <name>adc_init</name>
                <anchorfile>hal_peripheral_adc_8c.html</anchorfile>
                <anchor>a2</anchor>
                <arglist>()</arglist>
            </member>
        </compound>
        <compound kind="namespace">
            <name>PolyVox</name>
            <filename>namespacePolyVox.html</filename>
            <class kind="class">PolyVox::Array</class>
        </compound>
        <compound kind="class">
            <name>PolyVox::Array</name>
            <filename>classPolyVox_1_1Array.html</filename>
        </compound>
    </tagfile>
    """)


@pytest.fixture
def examples_tag_file():
    basedir = os.path.join(os.path.dirname(__file__), '../examples')
    extensions = None
    tagfile = None
    with open(os.path.join(basedir, 'Doxyfile')) as doxyfile:
        for line in doxyfile:
            if line.startswith('FILE_PATTERNS'):
                extensions = line.split('=')[1].strip().split(',')
            elif line.startswith('GENERATE_TAGFILE'):
                tagfile_name = line.split('=')[1].strip()
                tagfile = os.path.join(basedir, tagfile_name)
    if None in [extensions, tagfile]:
        raise RuntimeError('Could not find FILE_PATTERNS or GENERATE_TAGFILE in Doxyfile')
    matches = []
    for extension in extensions:
        # Sources may live in a subdirectory of ``examples`` (e.g. ``examples/src``),
        # so search recursively rather than only at the top level.
        m = glob.glob(os.path.join(basedir, '**', extension), recursive=True)
        matches.extend(m)

    if not os.path.isfile(tagfile):
        recreate = True
    else:
        latest_file_changed = max(datetime.datetime.fromtimestamp(os.stat(f).st_mtime) for f in matches)
        tagfile_changed = datetime.datetime.fromtimestamp(os.stat(tagfile).st_mtime)
        if latest_file_changed > tagfile_changed:
            recreate = True
        else:
            recreate = False

    if recreate:
        subprocess.call('doxygen', cwd=basedir)

    return tagfile


@pytest.mark.parametrize('symbol, file', [
    ('my_func', 'my__lib_8h.html'),
    ('my_func()', 'my__lib_8h.html'),
    ('my_namespace::my_func', 'namespacemy__namespace.html'),
    ('my_lib.h', 'my__lib_8h.html'),
    ('my_lib.h::my_func', 'my__lib_8h.html'),
    ('my_namespace', 'namespacemy__namespace.html'),
    ('my_namespace::MyClass', 'classmy__namespace_1_1MyClass.html'),
    ('my_lib.h::MY_MACRO', 'my__lib_8h.html'),
    ('my_namespace::MyClass::my_method', 'classmy__namespace_1_1MyClass.html'),
    ('ClassesGroup', 'group__ClassesGroup.html'),
])
def test_file_html(examples_tag_file, symbol, file):
    tag_file = ET.parse(examples_tag_file)
    mapping = doxylink.SymbolMap(tag_file)

    assert mapping[symbol].file.startswith(file)


@pytest.mark.parametrize('symbol1, symbol2', [
    ('my_func', 'my_lib.h::my_func'),
])
def test_file_equivalent(examples_tag_file, symbol1, symbol2):
    tag_file = ET.parse(examples_tag_file)
    mapping = doxylink.SymbolMap(tag_file)

    assert mapping[symbol1].file == mapping[symbol2].file


@pytest.mark.parametrize('symbol1, symbol2', [
    ('my_func', 'my_namespace::my_func'),
    ('my_func()', 'my_func(int)'),
    ('my_func(float)', 'my_func(int)'),
])
def test_file_different(examples_tag_file, symbol1, symbol2):
    tag_file = ET.parse(examples_tag_file)
    mapping = doxylink.SymbolMap(tag_file)

    assert mapping[symbol1].file != mapping[symbol2].file


def test_parse_tag_file(examples_tag_file):
    tag_file = ET.parse(examples_tag_file)
    mapping = doxylink.parse_tag_file(tag_file, None)

    def has_entry(name):
        """
        Checks if we have at least one entry with the specified name
        """
        return any(filter(lambda entry: entry.name == name, mapping))

    assert has_entry('my_lib.h')
    assert has_entry('my_lib.h::my_func')
    assert has_entry('my_namespace')
    assert has_entry('my_namespace::MyClass')
    assert has_entry('my_lib.h::MY_MACRO')
    assert has_entry('my_namespace::MyClass::my_method')
    assert has_entry('ClassesGroup')


@pytest.mark.parametrize('symbol, expected_matches', [
    ('my_namespace', {'my_namespace'}),
    ('my_namespace::MyClass', {'my_namespace::MyClass'}),
    ('my_namespace.MyClass', {'my_namespace::MyClass'}),
    ('MyClass', {'my_namespace::MyClass', 'my_namespace::MyClass::MyClass', 'MyClass', 'MyClass::MyClass',
                 'MyCompany::MyApp::MyClass', 'MyCompany::MyApp::MyClass::MyClass',
                 'MyCompany::OtherApp::MyClass', 'MyCompany::OtherApp::MyClass::MyClass',
                 'mypackage::my_module::MyClass'}),
    ('my_lib.h::MY_MACRO', {'my_lib.h::MY_MACRO'}),
    ('my_lib.h.MY_MACRO', {'my_lib.h::MY_MACRO'}),
    ('MY_MACRO', {'my_lib.h::MY_MACRO'}),
    ('my_namespace::MyClass::my_method', {'my_namespace::MyClass::my_method'}),
    ('my_namespace.MyClass.my_method', {'my_namespace::MyClass::my_method'}),
    ('MyClass::my_method', {'my_namespace::MyClass::my_method', 'mypackage::my_module::MyClass::my_method'}),
    ('MyClass.my_method', {'my_namespace::MyClass::my_method', 'mypackage::my_module::MyClass::my_method'}),
    ('ClassesGroup', {'ClassesGroup'}),
    ('lassesGroup', set()),
    ('yClass::my_method', set()),
    ('yClass.my_method', set()),
    ('MyCompany::MyApp::MyClass', {'MyCompany::MyApp::MyClass'}),
    ('MyCompany.MyApp.MyClass', {'MyCompany::MyApp::MyClass'}),
    ('mypackage::my_module::MyClass', {'mypackage::my_module::MyClass'}),
    ('mypackage.my_module.MyClass', {'mypackage::my_module::MyClass'}),
])
def test_find_url_piecewise(examples_tag_file, symbol, expected_matches):
    tag_file = ET.parse(examples_tag_file)
    mapping = doxylink.SymbolMap(tag_file)

    matches = mapping._find_entries(doxylink.canonicalise_separators(symbol), None, None)
    matched_names = {entry.name for entry in matches}

    assert expected_matches == matched_names
    assert set(matches).issubset(set(mapping._entries))


@pytest.mark.parametrize('str_to_validate, expected', [
    ('http://example.com', True),
    ('https://example.com/sub', True),
    ('http://1.1.1.1', True),
    ('http://1.1.1.1/sub', True),
    ('http://localhost', True),
    ('ftp://example.com', True),
    ('example', False),
    ('http_dir', False),
    ('http://1.2.3', False),
])
def test_is_url(str_to_validate, expected):
    result = doxylink.is_url(str_to_validate)
    assert result == expected


@pytest.mark.parametrize('values, out_rootdir, out_pdf', [
    (['doxygen/project.tag', 'https://example.com'], 'https://example.com', ''),
    (['doxygen/project.tag', 'https://example.com', ''], 'https://example.com', ''),
    (['doxygen/project.tag', 'doxygen.pdf'], '', 'doxygen.pdf'),
    (['doxygen/project.tag', 'https://example.com', 'doxygen.pdf'], 'https://example.com', 'doxygen.pdf'),
])
def test_extract_configuration_pass(values, out_rootdir, out_pdf):
    tag_filename, rootdir, pdf_filename = doxylink.extract_configuration(values)
    assert rootdir == out_rootdir
    assert pdf_filename == out_pdf


@pytest.mark.parametrize('values', [
    (['doxygen/project.tag']),
    (['doxygen/project.tag', 'https://example.com', 'doxygen.pdf', 'fail']),
])
def test_extract_configuration_fail(values):
    with pytest.raises(ValueError):
        doxylink.extract_configuration(values)


@pytest.mark.parametrize('tag_filename, rootdir, pdf_filename, builder', [
    ('doxygen/project.tag', 'https://example.com', '', 'html'),
    ('doxygen/project.tag', '', 'doxygen.pdf', 'latex'),
    ('doxygen/project.tag', 'html/doxygen', 'doxygen.pdf', 'latex'),
])
def test_process_configuration_pass(tag_filename, rootdir, pdf_filename, builder):
    app = MagicMock()
    app.builder.format = builder
    with LogCapture() as l:
        doxylink.process_configuration(app, tag_filename, rootdir, pdf_filename)
    l.check()


@pytest.mark.parametrize('rootdir, pdf_filename, builder, msg', [
    ('', 'doxygen.pdf', 'html',
     "Linking from HTML to Doxygen pdf ('doxygen.pdf') is not supported. "
     "Consider setting the root directory of Doxygen's HTML output as value instead."),
    ('https://example.com', '', 'latex',
     "Linking from PDF to remote Doxygen html is not supported yet; got 'https://example.com'."
     "Consider linking to a Doxygen pdf file instead as third element of the tuple in the `doxylink` config variable."),
    ('html/doxygen', '', 'latex',
     "Linking from PDF to local Doxygen html is not possible; got 'html/doxygen'."
     "Consider linking to a Doxygen pdf file instead as third element of the tuple in the `doxylink` config variable."),
])
def test_process_configuration_warn(rootdir, pdf_filename, builder, msg):
    app = MagicMock()
    app.builder.format = builder
    with LogCapture() as l:
        doxylink.process_configuration(app, 'doxygen/project.tag', rootdir, pdf_filename)
    l.check(('sphinx.sphinxcontrib.doxylink.doxylink', 'WARNING', msg))


def test_parse_error_ignore_regexes():
    # Create a modified tag file content with problematic entries
    problematic_xml = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<tagfile>
    <compound kind="file">
        <name>test.h</name>
        <filename>test_8h</filename>
        <member kind="function">
            <name>foo</name>
            <arglist>(transform_pb2.Rotation2f a)</arglist>
            <anchor>1234</anchor>
        </member>
        <member kind="function">
            <name>bad</name>
            <arglist>(*int i)</arglist>
            <anchor>5678</anchor>
        </member>
        <member kind="function">
            <name>baz</name>
            <arglist>(int i, float f)</arglist>
            <anchor>9012</anchor>
        </member>
        <member kind="function">
            <name>unexpected</name>
            <arglist>(*int i)</arglist>
            <anchor>5678</anchor>
        </member>
    </compound>
</tagfile>"""

    # Write temporary tag file
    test_tag_file = 'test_temp.tag'
    with open(test_tag_file, 'w') as f:
        f.write(problematic_xml)

    try:
        tag_file = ET.parse(test_tag_file)
        patterns = [r'kipping function test\.h::foo', r'kipping.*bad']

        with LogCapture() as log:
            mapping = doxylink.parse_tag_file(tag_file, patterns)

            # Verify that the mapping still contains valid entries
            assert any(entry.name.endswith('baz') for entry in mapping)

            # Verify that messages matching our patterns were not logged
            assert not any('test.h::foo' in record.msg for record in log.records)
            assert not any('bar' in record.msg for record in log.records)

            # Verify other error messages were logged
            assert any('Skipping' in record.msg for record in log.records)

    finally:
        if os.path.exists(test_tag_file):
            os.unlink(test_tag_file)


def test_create_role_adds_doxylink_css_class():
    entry = MagicMock()
    entry.file = 'foo.html'
    entry.kind = 'namespace'

    tag_filename = __file__  # any existing file; the cache is seeded as up to date so it is never parsed
    cache_name = 'doxylink_css_class_test'

    class FakeEnv:
        pass

    env = FakeEnv()
    env.doxylink_cache = {
        cache_name: {
            'mapping': {'foo': entry},
            'mtime': os.path.getmtime(tag_filename),
            'version': doxylink.__version__,
        }
    }

    app = MagicMock()
    app.env = env
    app.config.doxylink_parse_error_ignore_regexes = []
    app.config.add_function_parentheses = True

    role = doxylink.create_role(app, tag_filename, 'https://example.com', cache_name)

    pnodes, messages = role('cpp:doxylink', ':cpp:doxylink:`foo`', 'foo', 1, MagicMock())

    assert messages == []
    assert len(pnodes) == 1
    assert pnodes[0]['classes'] == ['doxylink']


@pytest.mark.parametrize('text, expected', [
    ('foo', (False, 'foo', 'foo')),
    ('Foo <bar>', (True, 'Foo', 'bar')),
    ('Foo <PolyVox::Array<0,ElementType>>', (True, 'Foo', 'PolyVox::Array<0,ElementType>')),
    ('Foo <ns::Map<int, std::vector<int>>>', (True, 'Foo', 'ns::Map<int, std::vector<int>>')),
    ('Foo <ns::Array<0,T>::method(int)>', (True, 'Foo', 'ns::Array<0,T>::method(int)')),
    ('Array\x00<0,T> <ns::Array<0,T>>', (True, 'Array\x00<0,T>', 'ns::Array<0,T>')),  # escaped '<' in the title
    ('PolyVox::Array\x00<0,ElementType>', (False, 'PolyVox::Array\x00<0,ElementType>', 'PolyVox::Array\x00<0,ElementType>')),  # escaped '<'
])
def test_split_explicit_title(text, expected):
    assert doxylink.split_explicit_title(text) == expected


@pytest.mark.parametrize('rootdir, expected', [
    ('https://example.com', 'https://example.com/foo.html'),
    (r'api\html', '../../api/html/foo.html'),
])
def test_create_role_explicit_title_with_template_target(tmp_path, rootdir, expected):
    symbol = 'PolyVox::Array<0,ElementType>'
    entry = MagicMock()
    entry.file = 'foo.html'
    entry.kind = 'class'

    tag_filename = __file__  # any existing file; the cache is seeded as up to date so it is never parsed
    cache_name = 'doxylink_template_title_test'

    class FakeEnv:
        pass

    env = FakeEnv()
    env.doxylink_cache = {
        cache_name: {
            'mapping': {symbol: entry},
            'mtime': os.path.getmtime(tag_filename),
            'version': doxylink.__version__,
        }
    }

    app = MagicMock()
    app.env = env
    app.config.doxylink_parse_error_ignore_regexes = []
    app.config.add_function_parentheses = True

    env.srcdir = str(tmp_path)
    inliner = MagicMock()
    inliner.document.attributes = {'source': str(tmp_path / 'guide' / 'user' / 'page.rst')}
    role = doxylink.create_role(app, tag_filename, rootdir, cache_name)

    text = f'Array <{symbol}>'
    pnodes, messages = role('cpp:doxylink', f':cpp:doxylink:`{text}`', text, 1, inliner)

    assert messages == []
    assert len(pnodes) == 1
    assert pnodes[0].astext() == 'Array'
    assert pnodes[0]['refuri'] == expected


@pytest.mark.parametrize('symbol, expected_file', [
    ('adc.c', None),  # ambiguous: could be either file, don't care which one wins
    ('src/bsp/drv/adc.c', 'bsp_drv_adc_8c.html'),
    ('drv/adc.c', 'bsp_drv_adc_8c.html'),
    ('src/hal/peripheral/adc.c', 'hal_peripheral_adc_8c.html'),
    ('peripheral/adc.c', 'hal_peripheral_adc_8c.html'),
])
def test_duplicate_filenames_disambiguated_by_path(symbol, expected_file):
    tag_file = ET.ElementTree(ET.fromstring(DUPLICATE_FILENAMES_IN_DIFFERENT_DIRS))
    mapping = doxylink.SymbolMap(tag_file)

    entry = mapping[symbol]
    if expected_file is not None:
        assert entry.file == expected_file


@pytest.mark.parametrize('symbol, expected_file', [
    ('adc_read', 'bsp_drv_adc_8c.html#a1'),
    ('bsp/drv/adc.c::adc_read', 'bsp_drv_adc_8c.html#a1'),
    ('adc_init', 'hal_peripheral_adc_8c.html#a2'),
    ('peripheral/adc.c::adc_init', 'hal_peripheral_adc_8c.html#a2'),
])
def test_members_of_path_qualified_files_are_reachable(symbol, expected_file):
    tag_file = ET.ElementTree(ET.fromstring(DUPLICATE_FILENAMES_IN_DIFFERENT_DIRS))
    mapping = doxylink.SymbolMap(tag_file)

    assert mapping[symbol].file == expected_file


def test_path_qualified_files_do_not_break_namespace_lookup():
    # Regression test: a naive path/filename delimiter could collide with '::' and break
    # ordinary namespace-qualified lookups. '/' cannot appear in a C++ symbol, so it doesn't.
    tag_file = ET.ElementTree(ET.fromstring(DUPLICATE_FILENAMES_IN_DIFFERENT_DIRS))
    mapping = doxylink.SymbolMap(tag_file)

    assert mapping['PolyVox::Array'].file == 'classPolyVox_1_1Array.html'
    assert mapping['PolyVox'].file == 'namespacePolyVox.html'


@pytest.mark.parametrize('http_date, expected', [
    ('Wed, 21 Oct 2015 07:28:00 GMT', 1445412480.0),  # IMF-fixdate
    ('Sun, 06 Nov 1994 08:49:37 GMT', 784111777.0),  # IMF-fixdate
    ('Sunday, 06-Nov-94 08:49:37 GMT', 784111777.0),  # obsolete RFC 850 format, two-digit year
    ('Sun Nov  6 08:49:37 1994', 784111777.0),  # obsolete asctime format, no time zone: UTC
    ('Wed, 21 Oct 2015 07:28:00 -0000', 1445412480.0),  # explicitly unknown offset: UTC
    ('Wed, 21 Oct 2015 07:28:00 +0200', 1445405280.0),  # non-compliant numeric offset is honoured
    ('Wed, 21 Oct 2015 07:28:00 UTC', 1445412480.0),
    ('wed, 21 oct 2015 07:28:00 gmt', 1445412480.0),
    ('  Wed, 21 Oct 2015 07:28:00 GMT  ', 1445412480.0),
    ('Thu, 01 Jan 1970 00:00:00 GMT', 0.0),
])
def test_http_date_to_timestamp(http_date, expected):
    assert doxylink.http_date_to_timestamp(http_date) == expected


@pytest.mark.parametrize('http_date', [
    None,
    '',
    'garbage',
    '2015-10-21T07:28:00Z',
    'Wed, 21 Foo 2015 07:28:00 GMT',
    'Wed, 32 Oct 2015 07:28:00 GMT',
    'Wed, 21 Oct 2015 25:28:00 GMT',
])
def test_http_date_to_timestamp_invalid(http_date):
    assert doxylink.http_date_to_timestamp(http_date) is None


@pytest.fixture
def non_utc_local_time(monkeypatch):
    if not hasattr(time, 'tzset'):
        pytest.skip('time.tzset is not available on this platform')
    monkeypatch.setenv('TZ', 'America/New_York')
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize('http_date', [
    'Sun Nov  6 08:49:37 1994',
    'Sun, 06 Nov 1994 08:49:37 -0000',
])
def test_http_date_to_timestamp_without_zone_ignores_local_time(non_utc_local_time, http_date):
    assert time.localtime(0).tm_gmtoff != 0
    assert doxylink.http_date_to_timestamp(http_date) == 784111777.0


def _remote_tag_file_app(monkeypatch, headers, cache=None):
    head_response = MagicMock(status_code=200, headers=CaseInsensitiveDict(headers))
    get_response = MagicMock(status_code=200, text=DUPLICATE_FILENAMES_IN_DIFFERENT_DIRS)
    head = MagicMock(return_value=head_response)
    get = MagicMock(return_value=get_response)
    monkeypatch.setattr(doxylink.requests, 'head', head)
    monkeypatch.setattr(doxylink.requests, 'get', get)

    class FakeEnv:
        pass

    env = FakeEnv()
    if cache is not None:
        env.doxylink_cache = cache

    app = MagicMock()
    app.env = env
    app.config.doxylink_parse_error_ignore_regexes = []
    return app, get


@pytest.mark.parametrize('headers, expected_mtime', [
    ({'Last-Modified': 'Wed, 21 Oct 2015 07:28:00 GMT'}, 1445412480.0),
    ({'last-modified': 'Wed, 21 Oct 2015 07:28:00 GMT'}, 1445412480.0),
    ({}, 2000000000.0),  # no header: fall back to the current time
    ({'Last-Modified': 'garbage'}, 2000000000.0),  # invalid header: fall back to the current time
])
def test_create_role_remote_tag_file_modification_time(monkeypatch, headers, expected_mtime):
    monkeypatch.setattr(doxylink.time, 'time', lambda: 2000000000.0)
    app, get = _remote_tag_file_app(monkeypatch, headers)
    cache_name = 'doxylink_remote_mtime_test'

    doxylink.create_role(app, 'https://example.com/tags.xml', 'https://example.com', cache_name)

    get.assert_called_once()
    assert app.env.doxylink_cache[cache_name]['mtime'] == expected_mtime
    assert app.env.doxylink_cache[cache_name]['mapping']['adc_read'].file == 'bsp_drv_adc_8c.html#a1'


@pytest.mark.parametrize('cached_mtime, refetched', [
    (1445412480.0, False),  # cache is as new as the remote tag file
    (1445412479.0, True),  # remote tag file is newer than the cache
])
def test_create_role_remote_tag_file_cache_freshness(monkeypatch, cached_mtime, refetched):
    cache_name = 'doxylink_remote_cache_test'
    cache = {cache_name: {'mapping': {}, 'mtime': cached_mtime, 'version': doxylink.__version__}}
    app, get = _remote_tag_file_app(monkeypatch, {'Last-Modified': 'Wed, 21 Oct 2015 07:28:00 GMT'}, cache)

    doxylink.create_role(app, 'https://example.com/tags.xml', 'https://example.com', cache_name)

    assert get.called == refetched
    assert app.env.doxylink_cache[cache_name]['mtime'] == 1445412480.0


def test_create_role_stale_cache_is_rebuilt_once(tmp_path):
    tag_filename = tmp_path / 'tags.xml'
    tag_filename.write_text(DUPLICATE_FILENAMES_IN_DIFFERENT_DIRS)
    cache_name = 'doxylink_stale_cache_test'

    class FakeEnv:
        pass

    env = FakeEnv()
    env.doxylink_cache = {
        cache_name: {
            'mapping': {},
            'mtime': os.path.getmtime(tag_filename) - 1,
            'version': doxylink.__version__,
        }
    }

    app = MagicMock()
    app.env = env
    app.config.doxylink_parse_error_ignore_regexes = []

    doxylink.create_role(app, str(tag_filename), 'https://example.com', cache_name)
    rebuilt = env.doxylink_cache[cache_name]
    assert rebuilt['mapping']['adc_read'].file == 'bsp_drv_adc_8c.html#a1'
    assert rebuilt['version'] == doxylink.__version__

    doxylink.create_role(app, str(tag_filename), 'https://example.com', cache_name)
    assert env.doxylink_cache[cache_name] is rebuilt


def make_symbol_map(*compounds):
    root = ET.Element('tagfile')
    for kind, name, filename, *members in compounds:
        compound = ET.SubElement(root, 'compound', kind=kind)
        ET.SubElement(compound, 'name').text = name
        ET.SubElement(compound, 'filename').text = filename
        for member_name, arglist, anchor in members:
            member = ET.SubElement(compound, 'member', kind='function')
            ET.SubElement(member, 'name').text = member_name
            ET.SubElement(member, 'anchorfile').text = filename
            ET.SubElement(member, 'anchor').text = anchor
            ET.SubElement(member, 'arglist').text = arglist
    return doxylink.SymbolMap(ET.ElementTree(root))


def test_resolve_reports_only_shortest_match_candidates():
    mapping = make_symbol_map(
        ('namespace', 'longer', 'longer.html', ('run', '(long)', 'a')),
        ('namespace', 'api', 'api.html', ('run', '(int)', 'b')),
        ('class', 'Box<T>', 'box.html', ('run', '()', 'c')),
    )

    entry, candidates = mapping.resolve('run')
    assert entry is mapping['run']
    assert entry.file == 'api.html#b'
    assert {candidate.signature for candidate in candidates} == {'api::run(int)', 'longer::run(long)'}


@pytest.mark.parametrize('symbol, expected', [
    ('Box', 'Box'),                 # exact match
    ('Only', 'api::Only'),          # single candidate
    ('Item', 'api::Item'),          # class preferred over its constructor
    ('get', 'api::Item::get'),      # unique non-template candidate
])
def test_resolve_unambiguous(symbol, expected):
    mapping = make_symbol_map(
        ('class', 'Box', 'box.html'),
        ('class', 'api::Box', 'other.html'),
        ('class', 'api::Only', 'only.html'),
        ('class', 'api::Item', 'item.html', ('Item', '()', 'ctor'), ('get', '()', 'get')),
        ('class', 'api::Item<T>', 'template.html', ('get', '()', 'get')),
    )

    entry, candidates = mapping.resolve(symbol)
    assert entry.name == expected
    assert candidates is None


@pytest.mark.parametrize('warn, target, expect_warning', [
    (None, 'adc.c', False),
    (False, 'adc.c', False),
    (True, 'adc.c', True),
    (True, 'drv/adc.c', False),
])
def test_create_role_warn_on_ambiguous(tmp_path, warn, target, expect_warning):
    tag_file = tmp_path / 'files.tag'
    tag_file.write_text(DUPLICATE_FILENAMES_IN_DIFFERENT_DIRS, encoding='utf-8')
    app = SimpleNamespace(config=SimpleNamespace(), env=SimpleNamespace())
    if warn is not None:
        app.config.doxylink_warn_on_ambiguous = warn
    role = doxylink.create_role(app, str(tag_file), 'https://example.com/', 'files')
    inliner = MagicMock()

    text = f'source <{target}>'
    links, messages = role('files', f':files:`{text}`', text, 12, inliner)

    assert messages == []
    assert links[0].astext() == 'source'
    assert links[0]['refuri'] == 'https://example.com/bsp_drv_adc_8c.html'
    if expect_warning:
        inliner.reporter.warning.assert_called_once()
        args, kwargs = inliner.reporter.warning.call_args
        assert kwargs['line'] == 12
        assert 'Ambiguous match for `adc.c`' in args[0]
        assert 'shortest match `src/bsp/drv/adc.c`' in args[0]
        assert 'src/hal/peripheral/adc.c' in args[0]
    else:
        inliner.reporter.warning.assert_not_called()


def test_class_specialization_edge_spacing():
    mapping = make_symbol_map(
        ('class', 'lab::Box<int>', 'compact.html'),
        ('struct', 'lab::Box< long >', 'spaced.html'),
        ('class', 'other::lab::Box<long>', 'other.html'),
        ('class', 'lab::Box<short>', 'first.html'),
        ('class', 'lab::Box< short >', 'second.html'),
    )

    assert mapping['lab::Box< int >'].file == 'compact.html'
    assert mapping['lab::Box<long>'].file == 'spaced.html'
    assert mapping['lab::Box<short>'].file == 'first.html'
    assert mapping['lab::Box< short >'].file == 'second.html'
    with pytest.raises(LookupError, match='Ambiguous'):
        mapping['lab::Box<short >']
    assert mapping['Box<long>'].file == 'other.html'  # Existing suffix lookup.
    assert mapping['Box< int >'].file == 'compact.html'
    with pytest.raises(LookupError):
        mapping['lab::Box<long>()']


@pytest.mark.parametrize('symbol, expected', [
    ('lab::Box', 'box.html'),
    ('lab::Pair<A,B>', 'pair.html'),
    ('lab::Pair< A , B >', 'pair.html'),
    ('lab.Pair<A, B>', 'pair.html'),
    ('Pair<A,B>', 'pair.html'),
    ('lab::Vec<Ptr<T>>', 'vec.html'),
    ('lab::Vec<Ptr<T> >', 'vec.html'),
    ('lab::Outer<int>::Inner<long>', 'inner.html'),
    ('Global<unsigned  int>', 'global.html'),
    ('lab::Ref<const T&>', 'ref.html'),
    ('lab::Box<int>::get', 'boxint.html#a1'),
    ('lab::Box<int>::get()', 'boxint.html#a1'),
    ('lab::Box<int>::set(int)', 'boxint.html#a2'),
    ('lab::Box<int>::set(long)', 'boxint.html#a3'),
])
def test_template_spacing(symbol, expected):
    mapping = make_symbol_map(
        ('class', 'lab::Box', 'box.html'),
        ('class', 'lab::Box< int >', 'boxint.html',
         ('get', '()', 'a1'), ('set', '(int value)', 'a2'), ('set', '(long value)', 'a3')),
        ('class', 'lab::Pair< A, B >', 'pair.html'),
        ('class', 'lab::Vec< Ptr< T > >', 'vec.html'),
        ('class', 'lab::Outer< int >::Inner< long >', 'inner.html'),
        ('struct', 'Global< unsigned int >', 'global.html'),
        ('class', 'lab::Ref< const T & >', 'ref.html'),
    )
    assert mapping[symbol].file == expected


@pytest.mark.parametrize('symbol', ['lab::Box<short>', 'Global<unsignedint>', 'lab::Box<int>::set(short)'])
def test_template_spacing_no_match(symbol):
    mapping = make_symbol_map(
        ('class', 'lab::Box< int >', 'boxint.html', ('set', '(int value)', 'a1')),
        ('struct', 'Global< unsigned int >', 'global.html'),
    )
    with pytest.raises(LookupError):
        mapping[symbol]
