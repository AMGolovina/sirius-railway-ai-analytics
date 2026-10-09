"""Exercise the Canvas map adapter with macOS's built-in JavaScriptCore."""
import ctypes
import json
import sys
import unittest
from pathlib import Path


@unittest.skipUnless(sys.platform == 'darwin', 'Requires system JavaScriptCore')
class ReconstructionMapTests(unittest.TestCase):
    def setUp(self):
        self.js = ctypes.CDLL('/System/Library/Frameworks/JavaScriptCore.framework/JavaScriptCore')
        pointer = ctypes.c_void_p
        definitions = [
            ('JSGlobalContextCreate', pointer, [pointer]),
            ('JSGlobalContextRelease', None, [pointer]),
            ('JSStringCreateWithUTF8CString', pointer, [ctypes.c_char_p]),
            ('JSEvaluateScript', pointer, [pointer, pointer, pointer, pointer, ctypes.c_int, ctypes.POINTER(pointer)]),
            ('JSValueToStringCopy', pointer, [pointer, pointer, ctypes.POINTER(pointer)]),
            ('JSStringGetMaximumUTF8CStringSize', ctypes.c_size_t, [pointer]),
            ('JSStringGetUTF8CString', ctypes.c_size_t, [pointer, ctypes.c_char_p, ctypes.c_size_t]),
            ('JSStringRelease', None, [pointer]),
        ]
        for name, result, arguments in definitions:
            function = getattr(self.js, name)
            function.restype, function.argtypes = result, arguments
        self.context = self.js.JSGlobalContextCreate(None)
        self.root = Path(__file__).resolve().parents[1]

    def tearDown(self):
        self.js.JSGlobalContextRelease(self.context)

    def text(self, value):
        string = self.js.JSValueToStringCopy(self.context, value, None)
        size = self.js.JSStringGetMaximumUTF8CStringSize(string)
        buffer = ctypes.create_string_buffer(size)
        self.js.JSStringGetUTF8CString(string, buffer, size)
        self.js.JSStringRelease(string)
        return buffer.value.decode()

    def evaluate(self, source):
        string = self.js.JSStringCreateWithUTF8CString(source.encode())
        exception = ctypes.c_void_p()
        value = self.js.JSEvaluateScript(self.context, string, None, None, 1, ctypes.byref(exception))
        self.js.JSStringRelease(string)
        if exception.value:
            self.fail(self.text(exception.value))
        return self.text(value)

    def load_openlayers(self):
        # The engine, geometries and renderer are real; only browser-only
        # primitives and the drawing surface are supplied by this harness.
        self.evaluate('var navigator={userAgent:""};var devicePixelRatio=1;'
                      'var document={createElement:function(){return {};}};'
                      'var TextEncoder=function(){};'
                      'TextEncoder.prototype.encode=function(s){return new Uint8Array(Array.from(s).map(c=>c.charCodeAt(0)));};'
                      'var TextDecoder=function(){};TextDecoder.prototype.decode=function(a){return String.fromCharCode(...a);};'
                      'var CanvasPattern=function(){};var CanvasGradient=function(){};'
                      'var createImageBitmap=function(c){return Promise.resolve(c);};')
        self.evaluate((self.root / 'static/vendor/openlayers/ol.js').read_text())
        self.evaluate('window.ol=ol;')

    def test_projection_geometry_rendering_and_missing_gps(self):
        self.evaluate('var window={}; var setTimeout=function(){return 1;}; var clearTimeout=function(){};'
                      'var AbortController=function(){this.signal={};this.abort=function(){};};')
        self.load_openlayers()
        self.evaluate((self.root / 'static/reconstruction-map.js').read_text())
        result = self.evaluate((self.root / 'tests/reconstruction_map_checks.js').read_text())
        self.assertIn('Map tests passed', result)

    def test_javascript_syntax(self):
        for name in ['dashboard.js', 'reconstruction.js', 'reconstruction-map.js']:
            with self.subTest(name=name):
                self.evaluate('new Function(' + json.dumps((self.root / 'static' / name).read_text()) + ')')

    def test_map_fetch_is_deduplicated_and_disposed(self):
        self.evaluate('var window={}; var calls=0; var setTimeout=function(){return 1;};'
                      'var clearTimeout=function(){}; var aborted=false;'
                      'var URLSearchParams=function(v){return v;};'
                      'var AbortController=function(){this.signal={};this.abort=function(){aborted=true;};};'
                      'var fetch=function(){calls++;return new Promise(function(){});};')
        self.evaluate((self.root / 'static/reconstruction-map.js').read_text())
        result = self.evaluate("var layer=new window.ReconstructionMap.Layer({lat:59.9,lon:30.4},function(){});"
                               "layer.ensure([0,0],100);layer.ensure([100,100],100);"
                               "if(calls!==1)throw Error('Duplicate request');layer.dispose();"
                               "if(!aborted)throw Error('Request not aborted'); 'passed';")
        self.assertEqual(result, 'passed')
