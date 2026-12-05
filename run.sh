for n in $(seq 25 100); do
    echo "========== N=$n =========="

    timeout --foreground --preserve-status --signal=INT 600s \
        python3 search.py "$n" \
        --forever \
        --beam-width 10000 || break
done