"""Structural analysis for Java, Kotlin, C, C++, C#, Go, Rust, PHP, Ruby and Swift."""

from __future__ import annotations

import pytest

from app.analyzers.symbols import StructureAnalyzer, _tree_sitter_specs, supported_languages
from app.analyzers.symbols.base import StructureResult, UsageKind
from app.analyzers.symbols.treesitter.languages.javascript import TSX
from app.analyzers.symbols.treesitter.parsing import default_grammars
from app.models.enums import StructureStatus, SymbolModifier, SymbolType, Visibility
from app.models.symbols import Symbol

T = SymbolType

SOURCES: dict[str, tuple[str, str]] = {
    "Java": ("src/com/acme/App.java", """\
package com.acme;

import java.util.List;

@Service
public class App extends Base implements Runnable {
    private static final int MAX = 3;
    private String name;

    public App(String name) { this.name = name; }

    @Override
    public void run() {
        if (name != null && name.isEmpty()) { helper(1); }
    }

    static int helper(int x, int... more) { return x; }

    interface Callback { void call(); }
}

enum Color implements Named { RED, GREEN; void paint() {} }

record Point(int x, int y) {}
"""),
    "Kotlin": ("src/User.kt", """\
package app

open class Base

data class User(val name: String) : Base(), Serializable {
    fun greet(greeting: String = "hi"): String = greeting + name

    private suspend fun load() {}

    companion object {
        fun create(): User = User("x")
    }
}

interface Repo : Store {
    fun find(id: Int): User
}

object Registry

enum class Color { RED, GREEN }

fun topLevel(a: Int) {}

const val LIMIT = 10

typealias Name = String
"""),
    "C": ("src/util.c", """\
#include <stdio.h>

typedef struct { int x; int y; } Point;

struct node { int value; struct node *next; };

enum color { RED, GREEN };

static int counter = 0;

int add(int a, int b) {
    if (a > 0 && b > 0) { return a + b; }
    return 0;
}

int prototype(void);

static char *name_of(struct node *n) { return 0; }
"""),
    "C++": ("src/app.cpp", """\
#include "app.h"

namespace acme {

class Base {
public:
    virtual void run() = 0;
};

class App : public Base {
public:
    App();
    void run() override;
    int count;
private:
    static int helper(int x) { return x; }
};

struct Point { int x; };

}

void acme::App::run() {}

using Alias = int;
"""),
    "C#": ("src/App.cs", """\
using System;

namespace Acme.Core
{
    [Serializable]
    public class App : BaseApp, IRunnable
    {
        private int count;
        public string Name { get; set; }
        public App() { }
        public async Task RunAsync(int times) { }
        public static void Main(string[] args) { }
    }

    public interface IRunnable : IDisposable
    {
        void Run();
    }

    public struct Point { public int X; }

    public enum Color { Red, Green }
}
"""),
    "Go": ("server/server.go", """\
package server

import "fmt"

type Server struct {
    Name string
    port int
}

type Handler interface {
    Serve() error
}

type ID = string

func (s *Server) Start(port int, host string) error {
    fmt.Println(host)
    return nil
}

func helper() {}

var Global = 1

const Max = 10
"""),
    "Rust": ("src/server.rs", """\
use std::io;

pub struct Server {
    name: String,
}

pub enum Color { Red, Green }

pub trait Handler: Send {
    fn serve(&self) -> i32;
}

impl Handler for Server {
    fn serve(&self) -> i32 { 1 }
}

impl Server {
    pub fn new(name: String) -> Self { Server { name } }
    async fn run(&mut self) {}
}

pub fn main() {}

const MAX: u32 = 1;

mod inner {
    fn hidden() {}
}
"""),
    "PHP": ("src/AuthService.php", """\
<?php

namespace App\\Services;

use App\\Models\\User;

abstract class AuthService extends BaseService implements Auth
{
    const MAX = 3;
    private $repo;

    public function __construct($repo) { $this->repo = $repo; }

    public static function make(int $a, $b = 1) { return new static($a); }
}

interface Auth extends Base
{
    public function login($user);
}

trait Loggable
{
    function log() {}
}

function helper($x) { return $x; }
"""),
    "Ruby": ("lib/billing/invoice.rb", """\
require 'json'

module Billing
  class Invoice < Base
    MAX = 3
    attr_reader :total

    def initialize(total)
      @total = total
    end

    def self.build(*args, **opts, &blk)
    end

    def pay!(amount = 0)
      return if amount.zero?
    end

    private

    def secret
    end
  end
end

def top_level(a)
end
"""),
    "Swift": ("Sources/Shapes.swift", """\
import Foundation

protocol Shape: AnyObject {
    func area() -> Double
}

class Circle: Base, Shape {
    var radius: Double = 1
    let id = 1

    init(radius: Double) {
        self.radius = radius
    }

    func area() -> Double {
        return radius * radius
    }

    static func unit() -> Circle {
        return Circle(radius: 1)
    }
}

struct Point {
    var x: Int
}

enum Color {
    case red
    case green
}

extension Circle: Equatable {
    func describe() -> String { return "circle" }
}

func top(_ a: Int, b: String) async throws {}
"""),
}

EXPECTED: dict[str, dict[str, SymbolType]] = {
    "Java": {
        "App": T.CLASS, "App.MAX": T.CONSTANT, "App.name": T.PROPERTY, "App.App": T.METHOD, "App.run": T.METHOD,
        "App.helper": T.METHOD, "App.Callback": T.INTERFACE, "App.Callback.call": T.METHOD, "Color": T.ENUM,
        "Color.RED": T.CONSTANT, "Color.GREEN": T.CONSTANT, "Color.paint": T.METHOD, "Point": T.CLASS,
        "Point.x": T.PROPERTY, "Point.y": T.PROPERTY,
    },
    "Kotlin": {
        "Base": T.CLASS, "User": T.CLASS, "User.name": T.PROPERTY, "User.greet": T.METHOD, "User.load": T.ASYNC_METHOD,
        "User.create": T.METHOD, "Repo": T.INTERFACE, "Repo.find": T.METHOD, "Registry": T.CLASS, "Color": T.ENUM,
        "Color.RED": T.CONSTANT, "Color.GREEN": T.CONSTANT, "topLevel": T.FUNCTION, "LIMIT": T.CONSTANT,
        "Name": T.TYPE,
    },
    "C": {
        "Point": T.STRUCT, "Point.x": T.PROPERTY, "Point.y": T.PROPERTY, "node": T.STRUCT, "node.value": T.PROPERTY,
        "node.next": T.PROPERTY, "color": T.ENUM, "color.RED": T.CONSTANT, "color.GREEN": T.CONSTANT,
        "counter": T.VARIABLE, "add": T.FUNCTION, "prototype": T.FUNCTION, "name_of": T.FUNCTION,
    },
    "C++": {
        "acme": T.MODULE, "acme.Base": T.CLASS, "acme.Base.run": T.METHOD, "acme.App": T.CLASS, "acme.App.App": T.METHOD,
        "acme.App.run": T.METHOD, "acme.App.count": T.PROPERTY, "acme.App.helper": T.METHOD, "acme.Point": T.STRUCT,
        "acme.Point.x": T.PROPERTY, "Alias": T.TYPE,
    },
    "C#": {
        "Acme.Core": T.MODULE, "Acme.Core.App": T.CLASS, "Acme.Core.App.count": T.PROPERTY,
        "Acme.Core.App.Name": T.PROPERTY, "Acme.Core.App.App": T.METHOD, "Acme.Core.App.RunAsync": T.ASYNC_METHOD,
        "Acme.Core.App.Main": T.METHOD, "Acme.Core.IRunnable": T.INTERFACE, "Acme.Core.IRunnable.Run": T.METHOD,
        "Acme.Core.Point": T.STRUCT, "Acme.Core.Point.X": T.PROPERTY, "Acme.Core.Color": T.ENUM,
        "Acme.Core.Color.Red": T.CONSTANT, "Acme.Core.Color.Green": T.CONSTANT,
    },
    "Go": {
        "Server": T.STRUCT, "Server.Name": T.PROPERTY, "Server.port": T.PROPERTY, "Handler": T.INTERFACE,
        "Handler.Serve": T.METHOD, "ID": T.TYPE, "Server.Start": T.METHOD, "helper": T.FUNCTION,
        "Global": T.VARIABLE, "Max": T.CONSTANT,
    },
    "Rust": {
        "Server": T.STRUCT, "Server.name": T.PROPERTY, "Color": T.ENUM, "Color.Red": T.CONSTANT,
        "Color.Green": T.CONSTANT, "Handler": T.INTERFACE, "Handler.serve": T.METHOD, "Server.serve": T.METHOD,
        "Server.new": T.METHOD, "Server.run": T.ASYNC_METHOD, "main": T.FUNCTION, "MAX": T.CONSTANT,
        "inner": T.MODULE, "inner.hidden": T.FUNCTION,
    },
    "PHP": {
        "App.Services": T.MODULE, "App.Services.AuthService": T.CLASS, "App.Services.AuthService.MAX": T.CONSTANT,
        "App.Services.AuthService.repo": T.PROPERTY, "App.Services.AuthService.__construct": T.METHOD,
        "App.Services.AuthService.make": T.METHOD, "App.Services.Auth": T.INTERFACE,
        "App.Services.Auth.login": T.METHOD, "App.Services.Loggable": T.CLASS, "App.Services.Loggable.log": T.METHOD,
        "App.Services.helper": T.FUNCTION,
    },
    "Ruby": {
        "Billing": T.MODULE, "Billing.Invoice": T.CLASS, "Billing.Invoice.MAX": T.CONSTANT,
        "Billing.Invoice.total": T.PROPERTY, "Billing.Invoice.initialize": T.METHOD, "Billing.Invoice.build": T.METHOD,
        "Billing.Invoice.pay!": T.METHOD, "Billing.Invoice.secret": T.METHOD, "top_level": T.FUNCTION,
    },
    "Swift": {
        "Shape": T.INTERFACE, "Shape.area": T.METHOD, "Circle": T.CLASS, "Circle.radius": T.PROPERTY,
        "Circle.id": T.PROPERTY, "Circle.init": T.METHOD, "Circle.area": T.METHOD, "Circle.unit": T.METHOD,
        "Point": T.STRUCT, "Point.x": T.PROPERTY, "Color": T.ENUM, "Color.red": T.CONSTANT, "Color.green": T.CONSTANT,
        "Circle.describe": T.METHOD, "top": T.ASYNC_FUNCTION,
    },
}

# Declared supertypes per language: (type, usage, written name)
BASES: dict[str, set[tuple[str, UsageKind, str]]] = {
    "Java": {("App", UsageKind.EXTENDS, "Base"), ("App", UsageKind.IMPLEMENTS, "Runnable"),
             ("Color", UsageKind.IMPLEMENTS, "Named")},
    "Kotlin": {("User", UsageKind.EXTENDS, "Base"), ("User", UsageKind.SUPERTYPE, "Serializable"),
               ("Repo", UsageKind.EXTENDS, "Store")},
    "C": set(),
    "C++": {("acme.App", UsageKind.EXTENDS, "Base")},
    "C#": {("Acme.Core.App", UsageKind.SUPERTYPE, "BaseApp"), ("Acme.Core.App", UsageKind.SUPERTYPE, "IRunnable"),
           ("Acme.Core.IRunnable", UsageKind.EXTENDS, "IDisposable")},
    "Go": set(),
    "Rust": {("Handler", UsageKind.EXTENDS, "Send"), ("Server", UsageKind.IMPLEMENTS, "Handler")},
    "PHP": {("App.Services.AuthService", UsageKind.EXTENDS, "BaseService"),
            ("App.Services.AuthService", UsageKind.IMPLEMENTS, "Auth"),
            ("App.Services.Auth", UsageKind.EXTENDS, "Base")},
    "Ruby": {("Billing.Invoice", UsageKind.EXTENDS, "Base")},
    "Swift": {("Shape", UsageKind.EXTENDS, "AnyObject"), ("Circle", UsageKind.SUPERTYPE, "Base"),
              ("Circle", UsageKind.SUPERTYPE, "Shape"), ("Circle", UsageKind.SUPERTYPE, "Equatable")},
}


OUT_OF_BODY_MEMBERS = frozenset({"C++", "Go", "Rust", "Swift"})


def analyze(language: str) -> StructureResult:
    path, text = SOURCES[language]
    return StructureAnalyzer().analyze(language, text, path)


def by_name(result: StructureResult) -> dict[str, Symbol]:
    return {symbol.qualified_name: symbol for symbol in result.symbols}


@pytest.mark.parametrize("language", sorted(SOURCES))
def test_symbols(language: str) -> None:
    result = analyze(language)

    assert result.status is StructureStatus.PARSED, language
    found = {symbol.qualified_name: symbol.symbol_type for symbol in result.symbols}
    assert found == EXPECTED[language]


@pytest.mark.parametrize("language", sorted(SOURCES))
def test_hierarchy_locations_and_ids(language: str) -> None:
    result = analyze(language)
    path, text = SOURCES[language]
    lines = text.splitlines()
    ids = {symbol.id for symbol in result.symbols}

    assert len(ids) == len(result.symbols)
    for symbol in result.symbols:
        assert symbol.file_path == path and symbol.language == language
        assert 1 <= symbol.start_line <= symbol.end_line <= len(lines)
        assert symbol.name in lines[symbol.start_line - 1] or symbol.name in ("init", "default") or symbol.start_line < symbol.end_line
        if symbol.parent_id is not None:
            assert symbol.parent_id in ids
            parent = next(other for other in result.symbols if other.id == symbol.parent_id)
            assert symbol.qualified_name == f"{parent.qualified_name}.{symbol.name}"
            # Go receivers, Rust impls, Swift extensions and C++ ``Type::method`` definitions
            # declare members after the type's body; everything else is lexically nested.
            if symbol.start_line > parent.end_line:
                assert language in OUT_OF_BODY_MEMBERS, symbol.qualified_name
            else:
                assert parent.start_line <= symbol.start_line and symbol.end_line <= parent.end_line
    assert [symbol.id for symbol in analyze(language).symbols] == [symbol.id for symbol in result.symbols]


@pytest.mark.parametrize("language", sorted(SOURCES))
def test_declared_supertypes(language: str) -> None:
    result = analyze(language)
    names = {symbol.id: symbol.qualified_name for symbol in result.symbols}

    found = {(names[use.source_id], use.usage, ".".join(use.parts)) for use in result.uses if use.source_id in names}
    assert found == BASES[language]


@pytest.mark.parametrize("language", sorted(SOURCES))
def test_function_metrics_are_present(language: str) -> None:
    for symbol in analyze(language).symbols:
        if symbol.symbol_type.is_callable:
            assert symbol.metrics is not None and symbol.metrics.line_count >= 1
            assert symbol.metrics.parameter_count is not None
        else:
            assert symbol.metrics is None


def test_parameters_and_details() -> None:
    java = by_name(analyze("Java"))
    assert [(p.name, p.annotation) for p in java["App.helper"].metadata.parameters] == [("x", "int"), ("more", "int")]
    assert java["App.run"].decorators == ["@Override"]
    assert java["App"].decorators == ["@Service"]
    assert java["App.name"].metadata.visibility is Visibility.PRIVATE
    assert {SymbolModifier.STATIC, SymbolModifier.READONLY} <= set(java["App.MAX"].metadata.modifiers)

    c = by_name(analyze("C"))
    assert c["prototype"].metrics.parameter_count == 0  # ``(void)``
    assert SymbolModifier.DECLARATION in c["prototype"].metadata.modifiers
    assert c["add"].metrics.cyclomatic_complexity == 3
    assert [p.name for p in c["name_of"].metadata.parameters] == ["n"]

    cpp = by_name(analyze("C++"))
    assert SymbolModifier.ABSTRACT in cpp["acme.Base.run"].metadata.modifiers
    assert cpp["acme.App.helper"].metadata.visibility is Visibility.PRIVATE
    assert cpp["acme.App.count"].metadata.visibility is Visibility.PUBLIC

    go = by_name(analyze("Go"))
    assert go["Server.Start"].parent_id == go["Server"].id  # method attached to its receiver type
    assert go["helper"].metadata.visibility is Visibility.INTERNAL
    assert [p.name for p in go["Server.Start"].metadata.parameters] == ["port", "host"]

    rust = by_name(analyze("Rust"))
    assert rust["Server.new"].parent_id == rust["Server"].id
    assert SymbolModifier.STATIC in rust["Server.new"].metadata.modifiers  # no ``self``
    assert rust["Server.run"].metrics.parameter_count == 0  # ``&mut self`` is the receiver

    ruby = by_name(analyze("Ruby"))
    assert ruby["Billing.Invoice.secret"].metadata.visibility is Visibility.PRIVATE
    assert ruby["Billing.Invoice.pay!"].metadata.visibility is Visibility.PUBLIC
    assert SymbolModifier.STATIC in ruby["Billing.Invoice.build"].metadata.modifiers
    assert [p.kind.value for p in ruby["Billing.Invoice.build"].metadata.parameters] == [
        "var_positional", "var_keyword", "block",
    ]

    kotlin = by_name(analyze("Kotlin"))
    assert SymbolModifier.STATIC in kotlin["User.create"].metadata.modifiers  # companion object
    assert kotlin["User.load"].metadata.visibility is Visibility.PRIVATE
    assert kotlin["Base"].metadata.visibility is None  # ``open`` is not a visibility

    swift = by_name(analyze("Swift"))
    assert swift["Circle.describe"].parent_id == swift["Circle"].id  # extension member
    assert [(p.name, p.annotation) for p in swift["top"].metadata.parameters] == [("a", "Int"), ("b", "String")]

    php = by_name(analyze("PHP"))
    assert [(p.name, p.annotation, p.default) for p in php["App.Services.AuthService.make"].metadata.parameters] == [
        ("$a", "int", None), ("$b", None, "1"),
    ]


def test_file_scoped_namespaces() -> None:
    csharp = StructureAnalyzer().analyze("C#", "namespace Acme.Web;\n\npublic class Home { void Index() {} }\n", "Home.cs")
    assert {s.qualified_name: s.symbol_type for s in csharp.symbols} == {
        "Acme.Web": T.MODULE, "Acme.Web.Home": T.CLASS, "Acme.Web.Home.Index": T.METHOD,
    }
    php = StructureAnalyzer().analyze("PHP", "<?php\nnamespace App\\Http;\nclass Kernel {}\n", "Kernel.php")
    assert [s.qualified_name for s in php.symbols] == ["App.Http", "App.Http.Kernel"]


def test_syntax_errors_never_invent_symbols() -> None:
    result = StructureAnalyzer().analyze("Java", "public class Ok { void a() {} }\nclass Broken { void b( { }\n", "X.java")
    assert result.status is StructureStatus.PARTIAL
    assert "Ok" in by_name(result)


def test_unsupported_languages() -> None:
    for language in ("Lua", "Markdown", "JSON", "Unknown"):
        result = StructureAnalyzer().analyze(language, "anything", "file")
        assert result.status is StructureStatus.UNSUPPORTED and result.symbols == ()
    assert supported_languages() >= {"Python", "JavaScript", "TypeScript", *SOURCES}


def test_language_specs_only_use_node_types_that_exist() -> None:
    """A misspelled node type would silently disable a handler or skew a metric."""
    specs = {**_tree_sitter_specs(), "TSX": TSX}
    for language, spec in specs.items():
        grammar = default_grammars().language(spec.grammar)
        assert grammar is not None, language
        names = set(spec.handlers) | spec.metrics.node_types() | set(spec.parameter_rules)
        missing = sorted(name for name in names if not grammar.id_for_node_kind(name, True))
        assert missing == [], f"{language}: {missing}"


def test_missing_grammar_degrades_to_unsupported(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.analyzers.symbols.treesitter import parsing

    registry = parsing.GrammarRegistry()
    monkeypatch.setitem(parsing.GRAMMARS, "go", ("tree_sitter_does_not_exist", "language"))
    monkeypatch.setattr(parsing, "default_grammars", lambda: registry)

    result = StructureAnalyzer().analyze("Go", SOURCES["Go"][1], "server.go")
    assert result.status is StructureStatus.UNSUPPORTED
    assert StructureAnalyzer().analyze("Rust", SOURCES["Rust"][1], "x.rs").status is StructureStatus.PARSED


def test_analyzer_failures_are_contained(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.analyzers.symbols import python as python_module

    def explode(self: object, text: str, path: str, language: str) -> StructureResult:
        raise RuntimeError("secret source text")

    monkeypatch.setattr(python_module.PythonStructureAnalyzer, "analyze", explode)
    assert StructureAnalyzer().analyze("Python", "x = 1", "a.py").status is StructureStatus.FAILED
