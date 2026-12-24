import sys

if __name__ == "__main__":
    if sys.argv[1:] == ['--doctor']:
        from .doctor import main
    else:
        from .dashboard import main
    raise SystemExit(main())
