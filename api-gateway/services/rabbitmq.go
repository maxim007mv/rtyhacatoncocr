package services

import (
	"context"
	"encoding/json"
	"fmt"
	"time"

	"github.com/google/uuid"
	amqp "github.com/rabbitmq/amqp091-go"
)

type QueueClient struct {
	conn      *amqp.Connection
	channel   *amqp.Channel
	queueName string
}

func NewQueueClient(cfg Config) (*QueueClient, error) {
	dsn := fmt.Sprintf(
		"amqp://%s:%s@%s:%s/",
		cfg.RabbitMQUser,
		cfg.RabbitMQPassword,
		cfg.RabbitMQHost,
		cfg.RabbitMQPort,
	)

	conn, err := amqp.Dial(dsn)
	if err != nil {
		return nil, err
	}

	channel, err := conn.Channel()
	if err != nil {
		_ = conn.Close()
		return nil, err
	}

	if _, err := channel.QueueDeclare(
		cfg.RabbitMQQueue,
		true,
		false,
		false,
		false,
		nil,
	); err != nil {
		_ = channel.Close()
		_ = conn.Close()
		return nil, err
	}

	return &QueueClient{
		conn:      conn,
		channel:   channel,
		queueName: cfg.RabbitMQQueue,
	}, nil
}

func (q *QueueClient) PublishOCRTask(ctx context.Context, taskID, objectKey, originalFilename string) error {
	celeryTaskID := uuid.NewString()

	body, err := json.Marshal([]any{
		[]string{taskID, objectKey, originalFilename},
		map[string]any{},
		map[string]any{
			"callbacks": nil,
			"errbacks":  nil,
			"chain":     nil,
			"chord":     nil,
		},
	})
	if err != nil {
		return err
	}

	headers := amqp.Table{
		"lang":          "py",
		"task":          "worker.process_document",
		"id":            celeryTaskID,
		"root_id":       celeryTaskID,
		"parent_id":     nil,
		"group":         nil,
		"eta":           nil,
		"expires":       nil,
		"retries":       0,
		"timelimit":     nil,
		"argsrepr":      fmt.Sprintf("(%q, %q, %q)", taskID, objectKey, originalFilename),
		"kwargsrepr":    "{}",
		"origin":        "api-gateway",
		"ignore_result": false,
	}

	return q.channel.PublishWithContext(ctx, "", q.queueName, false, false, amqp.Publishing{
		ContentType:     "application/json",
		ContentEncoding: "utf-8",
		DeliveryMode:    amqp.Persistent,
		Timestamp:       time.Now().UTC(),
		CorrelationId:   celeryTaskID,
		Headers:         headers,
		Body:            body,
	})
}

func (q *QueueClient) Close() {
	if q.channel != nil {
		_ = q.channel.Close()
	}
	if q.conn != nil {
		_ = q.conn.Close()
	}
}
