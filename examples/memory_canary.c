/* Deliberately faulty positive controls, used only by sanitizer tests. */
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    if (!strcmp(argv[1], "asan")) {
        volatile int index = 2;
        int *data = malloc(sizeof(int));
        if (!data) return 3;
        data[0] = 7;
        data[index] = 9;
        printf("%d\n", data[0]);
        free(data);
    } else if (!strcmp(argv[1], "ubsan")) {
        volatile int value = INT_MAX;
        volatile int one = 1;
        printf("%d\n", value + one);
    } else if (strcmp(argv[1], "clean")) {
        return 2;
    }
    return 0;
}
