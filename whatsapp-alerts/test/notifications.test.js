import test from 'node:test';
import assert from 'node:assert/strict';
import { NotificationService, validateNotifyRequest } from '../src/notifications.js';
import { MemoryStore } from './support/memory-store.js';

const OCCURRED_AT = '2026-12-27T22:08:49-05:00';

/** Payload built by backend/history_alerts.py:build_consultation_payload(). */
function consultationBody(overrides = {}, payloadOverrides = {}) {
  return {
    event_id: 'consult_abc12345',
    event: 'CONSULTATION',
    occurred_at: OCCURRED_AT,
    payload: {
      user_id: 42,
      user_email: 'cliente@ejemplo.com',
      query_type: 'dni_premium',
      query_type_label: 'Consulta por DNI (premium)',
      search_term: '72****76',
      query_status: 'completed',
      result: 'Se obtuvieron datos del titular.',
      result_fields: [
        { label: 'DNI', value: '72****76' },
        { label: 'Nombres', value: 'JUAN CARLOS' },
        { label: 'Teléfono', value: '987 654 321' },
      ],
      bot_username: 'InfOrDAtaa1_BoT',
      account_label: 'Cuenta 1',
      account_id: 3,
      duration_ms: 1234,
      operation_id: '6f0e2c3a-1b2c-4d5e-8f90-1234567890ab',
      free_search_consumed: true,
      free_search_remaining: 2,
      free_search_limit: 5,
      ...payloadOverrides,
    },
    ...overrides,
  };
}

function expectHttpError(fn, status, code) {
  try {
    fn();
  } catch (error) {
    assert.equal(error?.status, status, `expected HTTP ${status}, got ${error?.status}`);
    if (code) assert.equal(error?.code, code);
    return error;
  }
  assert.fail('expected an HttpError');
}

test('the real backend CONSULTATION payload is accepted, stored, and rendered as a detailed report', async () => {
  const store = new MemoryStore();
  const service = new NotificationService({ store, alertsEnabled: true });
  const result = await service.submit(consultationBody());

  assert.equal(result.httpStatus, 202);
  assert.equal(result.body.status, 'pending');
  assert.equal(result.body.deduplicated, false);
  assert.equal(store.notifications.length, 1);

  const row = store.notifications[0];
  assert.equal(row.eventType, 'CONSULTATION');
  assert.equal(row.status, 'pending');

  // Checklist: type, searched data, real result, status, reason, service,
  // account and date/time are all in the WhatsApp message.
  for (const expected of [
    'Tipo de consulta: Consulta por DNI (premium)',
    'Dato buscado: 72****76',
    'Estado: Completada',
    'Resultado: Se obtuvieron datos del titular.',
    'Motivo: No aplica (consulta completada correctamente).',
    'Servicio: RENIEC / DNI',
    'Cuenta: Cuenta 1',
    'Fecha y hora: 27/12/2026 22:08:49 (hora Perú)',
    '• DNI: 72****76',
    '• Nombres: JUAN CARLOS',
    '• Teléfono: 98*****21',
    'Cuota gratuita: consumida · restan 2 de 5',
    'Duración: 1234 ms',
  ]) {
    assert.ok(row.message.includes(expected), `message should include: ${expected}`);
  }

  // No real bot names in the notification, and none persisted raw.
  assert.ok(!row.message.includes('InfOrDAtaa1_BoT'));
  assert.equal(row.payload.bot_username, '[servicio]');
  assert.ok(!JSON.stringify(row.payload).includes('InfOrDAtaa1_BoT'));

  // Sensitive values are masked before storage as defence in depth.
  assert.equal(row.payload.result_fields[2].value, '98*****21');
  assert.ok(!JSON.stringify(row.payload).includes('987 654 321'));
});

test('CONSULTATION is deduplicated by event_id and never enqueued twice', async () => {
  const store = new MemoryStore();
  const service = new NotificationService({ store, alertsEnabled: true });

  const first = await service.submit(consultationBody());
  const second = await service.submit(consultationBody());

  assert.equal(first.httpStatus, 202);
  assert.equal(second.httpStatus, 200);
  assert.equal(second.body.deduplicated, true);
  assert.equal(store.notifications.length, 1);
});

test('alerts disabled still records the alert as skipped (no send)', async () => {
  const store = new MemoryStore();
  const service = new NotificationService({ store, alertsEnabled: false });
  const result = await service.submit(consultationBody());
  assert.equal(result.httpStatus, 202);
  assert.equal(result.body.status, 'skipped');
  assert.equal(result.body.disabled, true);
  assert.equal(store.notifications[0].status, 'skipped');
  assert.equal(store.notifications[0].lastError, 'alerts_disabled');
});

test('all backend event payload shapes validate, including GEO_BLOCKED and service/where aliases', () => {
  const samples = [
    {
      event_id: 'geo_block_abc123',
      event: 'GEO_BLOCKED',
      payload: {
        user_id: 9,
        user_email: 'visitante@ejemplo.com',
        ip: '203.0.113.10',
        location: 'Estados Unidos (US)',
        reason: 'Acceso bloqueado desde fuera de Perú: Estados Unidos (US)',
        result: 'Consulta bloqueada; IP registrada en bloqueos',
        detail: 'Acceso desde fuera de Perú',
      },
    },
    {
      event_id: 'unhandled_abc123',
      event: 'SYSTEM_ERROR',
      payload: {
        service: 'backend',
        where: 'POST /api/dni/72123476',
        error_code: 'RuntimeError',
        reason: 'Excepción no controlada en el backend',
        result: 'HTTP 500',
      },
    },
    {
      event_id: 'error_abc12345',
      event: 'SYSTEM_ERROR',
      payload: {
        user_id: 42,
        where: 'consulta/dni',
        reason: 'server_error',
        result: 'HTTP 500',
        operation_id: 'abc-123',
      },
    },
    {
      event_id: 'test_message_abc123',
      event: 'TEST_MESSAGE',
      payload: {
        detail: 'Prueba manual solicitada por admin@ejemplo.com',
        result: 'Mensaje de prueba encolado; verifica la recepción en WhatsApp',
      },
    },
    {
      event_id: 'repeat_dni_abc123',
      event: 'REPEATED_DNI',
      payload: {
        user_id: 42,
        user_email: 'cliente@ejemplo.com',
        dni_masked: '72****76',
        count: 5,
        threshold: 4,
        window_minutes: 60,
        reason: '5 consultas al mismo DNI en 60 minutos',
        result: 'Alerta registrada; revisar antes de banear',
        suspicion: 'alta',
        incident_id: 12,
      },
    },
    {
      event_id: 'pattern_abc123',
      event: 'DNI_PATTERN',
      payload: {
        user_id: 42,
        user_email: 'cliente@ejemplo.com',
        count: 6,
        distinct: 4,
        window_minutes: 10,
        pattern_types: 'secuencial, prefijo',
        reason: 'Patrones sospechosos: secuencial, prefijo',
        result: 'Alerta registrada; revisar antes de banear',
        suspicion: 'media',
        incident_id: 13,
      },
    },
    {
      event_id: 'test_dni_abc123',
      event: 'TEST_DNI_USED',
      payload: {
        user_id: 42,
        user_email: 'cliente@ejemplo.com',
        dni_masked: '72****76',
        reason: 'Uso de DNI de prueba no autorizado',
        result: 'Cuenta baneada automáticamente · IP bloqueada',
      },
    },
    {
      event_id: 'auto_ban_abc123',
      event: 'AUTO_BAN',
      payload: {
        user_id: 42,
        user_email: 'cliente@ejemplo.com',
        dni_masked: '72****76',
        reason: 'Uso de DNI de prueba no autorizado',
        result: 'Baneo automático ejecutado',
      },
    },
    {
      event_id: 'payment_abc123',
      event: 'PAYMENT',
      payload: {
        user_id: 42,
        user_email: 'cliente@ejemplo.com',
        plan: 'Plan Premium',
        amount: 19.9,
        currency: 'PEN',
        provider: 'yape',
        reference: 'compra-123',
        credits_added: 100,
        result: 'Pago aprobado y beneficio acreditado',
      },
    },
  ];

  for (const body of samples) {
    const validated = validateNotifyRequest(body);
    assert.equal(validated.event, body.event);
  }

  // service wins over the where alias when both are sent (canonical first).
  const validated = validateNotifyRequest(samples[1]);
  assert.equal(validated.payload.service, 'backend');
});

test('unknown fields, destination fields, secrets and full DNI fields are rejected', () => {
  expectHttpError(
    () => validateNotifyRequest(consultationBody({}, { raw_text: 'texto crudo del bot' })),
    400,
    'invalid_payload',
  );
  expectHttpError(
    () => validateNotifyRequest(consultationBody({}, { to: '+51928669585' })),
    400,
    'forbidden_payload_field',
  );
  expectHttpError(
    () => validateNotifyRequest(consultationBody({}, { recipient: '51928669585' })),
    400,
    'forbidden_payload_field',
  );
  expectHttpError(
    () => validateNotifyRequest(consultationBody({}, { access_token: 'abc' })),
    400,
    'forbidden_payload_field',
  );
  expectHttpError(
    () => validateNotifyRequest(consultationBody({}, { dni: '72123476' })),
    400,
    'forbidden_dni_field',
  );
  expectHttpError(
    () => validateNotifyRequest(consultationBody({}, { search_term: '72123476' })),
    400,
    'unmasked_dni',
  );
});

test('result_fields rejects malformed shapes and oversized lists', () => {
  const badShapes = [
    'not-an-array',
    { label: 'DNI', value: '72****76' },
    ['plain string'],
    [{ label: 'DNI' }],
    [{ label: 'DNI', value: 123 }],
    [{ label: 'DNI', value: { nested: 'no' } }],
    [{ label: 'DNI', value: '72****76', extra: 'no' }],
  ];
  for (const value of badShapes) {
    expectHttpError(
      () => validateNotifyRequest(consultationBody({}, { result_fields: value })),
      400,
      'invalid_payload_field',
    );
  }

  const tooMany = Array.from({ length: 26 }, (_, i) => ({ label: `C${i}`, value: `V${i}` }));
  expectHttpError(
    () => validateNotifyRequest(consultationBody({}, { result_fields: tooMany })),
    400,
    'invalid_payload_field',
  );

  const maxAllowed = Array.from({ length: 25 }, (_, i) => ({ label: `C${i}`, value: `V${i}` }));
  const validated = validateNotifyRequest(consultationBody({}, { result_fields: maxAllowed }));
  assert.equal(validated.payload.result_fields.length, 25);
});

test('free_search_consumed must be a real boolean and free-search counters must be integers', () => {
  for (const value of ['true', 1, 'yes']) {
    expectHttpError(
      () => validateNotifyRequest(consultationBody({}, { free_search_consumed: value })),
      400,
      'invalid_payload_field',
    );
  }
  for (const key of ['free_search_remaining', 'free_search_limit']) {
    for (const value of [-1, 1.5, '5', null]) {
      if (value === null) {
        // null is treated as absent by the normalizer
        const validated = validateNotifyRequest(consultationBody({}, { [key]: null }));
        assert.equal(validated.payload[key], undefined);
        continue;
      }
      expectHttpError(
        () => validateNotifyRequest(consultationBody({}, { [key]: value })),
        400,
        'invalid_payload_field',
      );
    }
  }
});

test('bot_username is accepted for contract compatibility but never stored or rendered raw', async () => {
  const store = new MemoryStore();
  const service = new NotificationService({ store, alertsEnabled: true });
  await service.submit(
    consultationBody({}, { bot_username: '@Bitxdatabot', provider: 'SINGDATA_BOT' }),
  );
  const row = store.notifications[0];
  assert.ok(!row.message.includes('Bitxdatabot'));
  assert.ok(!row.message.includes('SINGDATA_BOT'));
  assert.equal(row.payload.bot_username, '[servicio]');
  assert.equal(row.payload.provider, '[servicio]');
});

test('a full DNI or grouped phone that slips into result_fields is masked, not stored raw', async () => {
  const store = new MemoryStore();
  const service = new NotificationService({ store, alertsEnabled: true });
  await service.submit(
    consultationBody(
      {},
      {
        result_fields: [
          { label: 'DNI', value: '72123476' },
          { label: 'DNI con espacios', value: '72 123 476' },
          { label: 'Teléfono', value: '+51 987 654 321' },
          { label: 'Contacto', value: 'Llamar al 987654321' },
        ],
      },
    ),
  );
  const row = store.notifications[0];
  const values = row.payload.result_fields.map((field) => field.value);
  assert.deepEqual(values, ['72****76', '72****76', '51*******21', 'Llamar al 98*****21']);
  for (const raw of ['72123476', '72 123 476', '987654321', '987 654 321']) {
    assert.ok(!leaks(row, raw), `stored payload/message must not include ${raw}`);
  }
});

function leaks(row, raw) {
  return JSON.stringify(row.payload).includes(raw) || row.message.includes(raw);
}

test('CONSULTATION failure carries reason, error_code and masked free-text details', async () => {
  const store = new MemoryStore();
  const service = new NotificationService({ store, alertsEnabled: true });
  await service.submit(
    consultationBody(
      {},
      {
        query_status: 'failed',
        result: 'No se entregaron resultados.',
        query_type: 'telefono_titular',
        query_type_label: 'Titular de número',
        search_term: '51******85',
        result_fields: [],
        free_search_consumed: false,
        reason: 'El bot @InfOrDAtaa1_BoT no respondió a tiempo para el teléfono 987 654 321',
        error_code: 'bot_timeout',
        detail: 'Timeout tras 60s; DNI 72123476',
      },
    ),
  );
  const row = store.notifications[0];
  assert.ok(row.message.includes('Estado: Fallida'));
  assert.ok(row.message.includes('Servicio: Telefonía'));
  assert.ok(row.message.includes('Código de error: bot_timeout'));
  assert.ok(row.message.includes('Motivo: El bot [servicio] no respondió a tiempo'));
  assert.ok(row.message.includes('Detalle: Timeout tras 60s; DNI 72****76'));
  assert.ok(!row.message.includes('InfOrDAtaa1_BoT'));
  assert.ok(!row.message.includes('987 654 321'));
  assert.ok(!row.message.includes('72123476'));
  assert.ok(row.message.includes('Sin datos devueltos.'));
});
