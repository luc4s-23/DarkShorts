import sys

if __name__ == "__main__":
    from .paths import configure_tools, project_root
    configure_tools(project_root(__file__))
    if sys.argv[1:] == ['--doctor']:
        from .doctor import main
    else:
        from .dashboard import main
    raise SystemExit(main())
