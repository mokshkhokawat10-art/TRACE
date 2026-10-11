from __future__ import annotations

from app.analyzers.imports import ExtractedImport, extract_imports, supports_imports
from app.models.enums import ImportKind


def modules(language: str, source: str) -> list[str]:
    return [item.module for item in extract_imports(language, source)]


def by_module(language: str, source: str) -> dict[str, ExtractedImport]:
    return {item.module: item for item in extract_imports(language, source)}


# --- Python -----------------------------------------------------------------

PYTHON_SOURCE = '''"""Module docstring mentioning import fake_from_docstring."""
import os
import os.path as osp, sys
from fastapi import FastAPI, Depends
from app.services.auth import (
    login,
    logout as sign_out,
)
from . import utils
from ..database import get_session
from .models import *

# import commented_out

def lazy():
    import json
    text = "import fake_from_string"
    return json, text
'''


def test_python_imports() -> None:
    assert modules("Python", PYTHON_SOURCE) == [
        "os", "os.path", "sys", "fastapi", "app.services.auth", ".", "..database", ".models", "json",
    ]


def test_python_import_details() -> None:
    imports = by_module("Python", PYTHON_SOURCE)

    assert imports["fastapi"].kind is ImportKind.FROM_IMPORT
    assert imports["fastapi"].names == ("FastAPI", "Depends")
    assert imports["app.services.auth"].names == ("login", "logout")
    assert imports["app.services.auth"].line == 5
    assert imports["os"].kind is ImportKind.IMPORT and imports["os"].line == 2
    assert imports["."].is_relative and imports["."].names == ("utils",)
    assert imports["..database"].is_relative
    assert not imports["fastapi"].is_relative
    assert imports[".models"].names == ("*",)


def test_python_fallback_for_unparseable_files() -> None:
    source = "import os, sys\nfrom app.core import config\nprint 'legacy python 2'\nfrom . import (a,\n  b)\n"
    imports = by_module("Python", source)

    assert list(imports) == ["os", "sys", "app.core", "."]
    assert imports["app.core"].names == ("config",)
    assert imports["."].names == ("a", "b")
    assert imports["."].line == 4


# --- JavaScript / TypeScript ---------------------------------------------------

JS_SOURCE = """import React from 'react';
import { useState,
         useEffect } from "react";
import * as path from 'node:path';
import './styles.css';
import type { User } from './types';
export { helper } from './helpers';
export * from '../shared';
const lodash = require('lodash');
const lazy = await import('./lazy.js');
const dynamic = import(`./locale/${lang}.js`);
// import commented from 'commented';
/* const hidden = require('hidden'); */
const text = "import fake from 'fake'";
config.require('not-a-module');
"""


def test_javascript_imports() -> None:
    assert modules("JavaScript", JS_SOURCE) == [
        "react", "react", "node:path", "./styles.css", "./types", "./helpers", "../shared", "lodash", "./lazy.js",
    ]


def test_javascript_import_kinds_and_lines() -> None:
    items = extract_imports("TypeScript", JS_SOURCE)
    kinds = {item.module: item.kind for item in items}

    assert kinds["./helpers"] is ImportKind.RE_EXPORT
    assert kinds["lodash"] is ImportKind.REQUIRE
    assert kinds["./lazy.js"] is ImportKind.DYNAMIC_IMPORT
    assert kinds["./types"] is ImportKind.IMPORT
    assert [item.line for item in items if item.module == "react"] == [1, 2]
    assert by_module("TypeScript", JS_SOURCE)["./types"].is_relative
    assert not by_module("TypeScript", JS_SOURCE)["lodash"].is_relative


# --- C / C++ ---------------------------------------------------------------------


def test_c_includes() -> None:
    source = '#include <stdio.h>\n#  include "util/helpers.h"\n/*\n#include "disabled.h"\n*/\n// #include "off.h"\n'
    imports = by_module("C", source)

    assert list(imports) == ["stdio.h", "util/helpers.h"]
    assert imports["util/helpers.h"].is_relative and imports["util/helpers.h"].line == 2
    assert not imports["stdio.h"].is_relative
    assert imports["stdio.h"].kind is ImportKind.INCLUDE


def test_cpp_includes() -> None:
    assert modules("C++", "#include <vector>\n#include \"engine.hpp\"\n") == ["vector", "engine.hpp"]


# --- JVM -------------------------------------------------------------------------


def test_java_imports() -> None:
    source = (
        "package com.acme;\n\n"
        "import java.util.List;\n"
        "import static org.junit.Assert.assertEquals;\n"
        "import com.acme.service.*;\n"
        "// import com.acme.Disabled;\n"
    )
    assert modules("Java", source) == ["java.util.List", "org.junit.Assert.assertEquals", "com.acme.service.*"]


def test_kotlin_imports() -> None:
    source = "import kotlinx.coroutines.*\nimport com.acme.Thing as Other\nimport com.acme.`fun`.Util\n"
    assert modules("Kotlin", source) == ["kotlinx.coroutines.*", "com.acme.Thing", "com.acme.fun.Util"]


def test_scala_imports() -> None:
    imports = by_module("Scala", "import scala.collection.mutable\nimport akka.actor.{Actor, Props => P}\nimport cats._\n")
    assert list(imports) == ["scala.collection.mutable", "akka.actor", "cats.*"]
    assert imports["akka.actor"].names == ("Actor", "Props")


# --- Other languages --------------------------------------------------------------


def test_go_imports() -> None:
    source = 'package main\n\nimport "fmt"\nimport (\n\t"net/http"\n\tlog "github.com/sirupsen/logrus"\n)\n'
    imports = by_module("Go", source)
    assert list(imports) == ["fmt", "net/http", "github.com/sirupsen/logrus"]
    assert imports["github.com/sirupsen/logrus"].line == 6


def test_rust_imports() -> None:
    source = "use std::collections::HashMap;\npub use crate::models::{User, Post};\nextern crate serde;\nmod config;\nuse super::util;\n"
    imports = by_module("Rust", source)
    assert list(imports) == ["std::collections::HashMap", "crate::models", "serde", "config", "super::util"]
    assert imports["config"].kind is ImportKind.MODULE
    assert imports["super::util"].is_relative


def test_csharp_usings() -> None:
    source = "using System;\nusing static System.Math;\nusing Json = Newtonsoft.Json;\nglobal using App.Core;\nusing var stream = Open();\n"
    assert modules("C#", source) == ["System", "System.Math", "Newtonsoft.Json", "App.Core"]


def test_php_imports() -> None:
    source = "<?php\nuse App\\Models\\User;\nrequire_once __DIR__ . '/dynamic.php';\nrequire_once 'lib/helpers.php';\n# include 'commented.php';\ninclude(\"views/header.php\");\n"
    assert modules("PHP", source) == ["App\\Models\\User", "lib/helpers.php", "views/header.php"]


def test_ruby_requires() -> None:
    imports = by_module("Ruby", "require 'json'\nrequire_relative '../lib/helper'\n# require 'commented'\n")
    assert list(imports) == ["json", "../lib/helper"]
    assert imports["../lib/helper"].is_relative and not imports["json"].is_relative


def test_shell_sources() -> None:
    source = "#!/bin/bash\nsource ./lib/common.sh\n. \"config.sh\"\nsource \"$DIR/dynamic.sh\"\n./not_sourced.sh\n"
    assert modules("Shell", source) == ["./lib/common.sh", "config.sh"]


def test_swift_imports() -> None:
    assert modules("Swift", "import Foundation\n@testable import MyApp\nimport struct Darwin.Foo\n") == [
        "Foundation", "MyApp", "Darwin.Foo",
    ]


def test_html_references() -> None:
    source = (
        "<!-- <script src='old.js'></script> -->\n"
        '<link rel="stylesheet" href="css/site.css">\n'
        '<link rel="icon" href="favicon.ico">\n'
        '<script type="module" src="./js/app.js"></script>\n'
        '<script src="https://cdn.example.com/lib.js"></script>\n'
        '<script src="{{ url_for(\'static\') }}"></script>\n'
    )
    imports = by_module("HTML", source)
    assert list(imports) == ["css/site.css", "./js/app.js", "https://cdn.example.com/lib.js"]
    assert imports["css/site.css"].line == 2
    assert not imports["https://cdn.example.com/lib.js"].is_relative


def test_css_imports() -> None:
    source = "/* @import 'old.css'; */\n@import url(\"base.css\");\n@import 'theme';\n@use 'sass:math';\n"
    assert modules("SCSS", source) == ["base.css", "theme", "sass:math"]


# --- General behaviour ----------------------------------------------------------


def test_unsupported_languages_return_no_imports() -> None:
    assert not supports_imports("Markdown")
    assert extract_imports("Markdown", "import os\n") == []
    assert extract_imports("Unknown", "#include <stdio.h>\n") == []


def test_empty_and_garbage_input_is_tolerated() -> None:
    for language in ("Python", "JavaScript", "C", "Java", "Go", "Rust", "PHP", "HTML", "CSS"):
        assert extract_imports(language, "") == []
        extract_imports(language, "\x00\x01 import ( { [ ' \" ` /* unterminated")
