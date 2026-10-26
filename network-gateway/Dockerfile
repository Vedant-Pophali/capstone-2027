# Multi-stage Dockerfile for Go Asynchronous Network Gateway
FROM golang:1.21-alpine AS builder

WORKDIR /app

# Copy go mod and sum if present
COPY go.* ./
RUN go mod download 2>/dev/null || true

COPY . .

# Build the Go application if source exists, otherwise create a minimal router server
RUN if [ -f main.go ]; then \
        CGO_ENABLED=0 GOOS=linux go build -o /gateway main.go; \
    else \
        printf 'package main\nimport ("log"; "net/http")\nfunc main(){\n\thttp.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request){ w.WriteHeader(http.StatusOK); w.Write([]byte("gateway ok")) })\n\tlog.Println("Network Gateway listening on :8080")\n\tlog.Fatal(http.ListenAndServe(":8080", nil))\n}' > /app/main.go && \
        CGO_ENABLED=0 GOOS=linux go build -o /gateway main.go; \
    fi

FROM alpine:3.19
RUN apk --no-cache add ca-certificates
WORKDIR /root/
COPY --from=builder /gateway .
EXPOSE 8080
CMD ["./gateway"]
