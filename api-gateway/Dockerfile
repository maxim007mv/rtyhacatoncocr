FROM golang:1.22-alpine AS builder

WORKDIR /app

COPY go.mod ./
RUN go mod download

COPY . .
RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -o /bin/api-gateway ./main.go

FROM gcr.io/distroless/base-debian12

COPY --from=builder /bin/api-gateway /api-gateway

EXPOSE 8080

ENTRYPOINT ["/api-gateway"]
