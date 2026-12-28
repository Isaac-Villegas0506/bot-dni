import test from 'node:test';
import assert from 'node:assert/strict';
import {
  LIMA_TIME_ZONE,
  formatAlertMessage,
  formatPeruDateTime,
  friendlyServiceLabel,
} from '../src/messages.js';

const OCCURRED_AT = '2026-12-27T22:08:49-05:00';
const PERU_TIME = '27/12/2026 22:08:49';

function consultation(overrides = {}) {
  return {
    eventId: 'consult_op_0001',
    event: 'CONSULTATION',
    occurredAt: OCCURRED_AT,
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
        { label: 'Dirección', value: 'Av. Ejemplo 123' },
      ],
      bot_username: '@InfOrDAtaa1_BoT',
      provider: 'InfOrDAtaa1_BoT',
      account_label: 'Cuenta 1',
      account_id: 3,
      duration_ms: 1234,
      operation_id: '6f0e2c3a-1b2c-4d5e-8f90-1234567890ab',
      free_search_consumed: true,
      free_search_remaining: 2,
      free_search_limit: 5,
      ...overrides,
    },
  };
}

test('CONSULTATION report includes type, searched data, real result, status, reason, service, account and date/time', () => {
  const message = formatAlertMessage(consultation());

  // Header / date-time in Peru time.
  assert.match(message, /ALERTA ADMIN — Consulta realizada/);
  assert.ok(message.includes(`Fecha y hora: ${PERU_TIME} (hora Perú)`));
  assert.equal(LIMA_TIME_ZONE, 'America/Lima');

  // Checklist requested by the user.
  assert.ok(message.includes('Tipo de consulta: Consulta por DNI (premium)'));
  assert.ok(message.includes('Dato buscado: 72****76'));
  assert.ok(message.includes('Estado: Completada'));
  assert.ok(message.includes('Resultado: Se obtuvieron datos del titular.'));
  assert.ok(message.includes('Motivo: No aplica (consulta completada correctamente).'));
  assert.ok(message.includes('Servicio: RENIEC / DNI'));
  assert.ok(message.includes('Cuenta: Cuenta 1'));

  // Real result fields are rendered, one per line.
  assert.ok(message.includes('Resultado real (datos devueltos)'));
  assert.ok(message.includes('• DNI: 72****76'));
  assert.ok(message.includes('• Nombres: JUAN CARLOS'));
  assert.ok(message.includes('• Dirección: Av. Ejemplo 123'));

  // Requester and execution metadata.
  assert.ok(message.includes('Usuario: 42'));
  assert.ok(message.includes('Email: cliente@ejemplo.com'));
  assert.ok(message.includes('Duración: 1234 ms'));
  assert.ok(message.includes('Cuota gratuita: consumida · restan 2 de 5'));
  assert.ok(message.includes('ID de operación: 6f0e2c3a-1b2c-4d5e-8f90-1234567890ab'));
});

test('CONSULTATION report never exposes real bot usernames or provider', () => {
  const message = formatAlertMessage(consultation());
  assert.ok(!message.includes('InfOrDAtaa1_BoT'));
  assert.ok(!message.includes('@InfOrDAtaa1_BoT'));
  assert.ok(!message.includes('provider'));
});

test('bot usernames are scrubbed from every free-text field, including query label and result fields', () => {
  const { eventId, event, occurredAt, payload } = consultation({
    query_type: 'dni',
    query_type_label: '@Bitxdatabot',
    bot_username: '@Bitxdatabot',
    provider: 'SINGDATA_BOT',
    query_status: 'failed',
    reason: 'El bot @SINGDATA_BOT y Bitxdatabot no respondieron; avisar a @soporte_bot',
    result: 'Error reportado por SINGDATA_BOT',
    result_fields: [{ label: 'Detalle', value: 'InfOrDAtaa1_BoT devolvió un error' }],
  });
  const message = formatAlertMessage({ eventId, event, occurredAt, payload });

  for (const botName of ['Bitxdatabot', 'SINGDATA_BOT', 'InfOrDAtaa1_BoT', 'soporte_bot']) {
    assert.ok(!message.includes(botName), `message must not include ${botName}`);
  }
  assert.ok(message.includes('[servicio]'));
  assert.ok(message.includes('• Detalle: [servicio] devolvió un error'));
});

test('friendly service labels are derived from the query type and never echo unknown values', () => {
  const cases = [
    ['dni', 'RENIEC / DNI'],
    ['dni_premium', 'RENIEC / DNI'],
    ['name', 'Búsqueda por nombre'],
    ['fiscalia_dni', 'Fiscalía'],
    ['caso_fiscal', 'Fiscalía'],
    ['reniec_c4_azul', 'RENIEC / Registro civil'],
    ['familiares_texto', 'RENIEC / Registro civil'],
    ['acta_nacimiento', 'RENIEC / Registro civil'],
    ['metadata', 'Metadatos'],
    ['busqueda_facial', 'Búsqueda facial'],
    ['telefono_titular', 'Telefonía'],
    ['delitos_dni', 'Denuncias'],
    ['policiales_antpol', 'Antecedentes'],
    ['penales_antpen', 'Antecedentes'],
    ['judiciales_antjud', 'Antecedentes'],
    ['record_vehicular', 'Vehículos'],
    ['vehiculo_soat', 'Vehículos'],
    ['sunat_ruc_dni', 'SUNAT'],
    ['propiedad_boleta', 'Propiedades'],
    ['propiedades_pdf', 'Propiedades'],
    ['receta_essalud', 'Recetas médicas'],
    ['descanso_minsa', 'Descansos médicos'],
    ['voucher_yape', 'Vouchers de pago'],
    ['nombres_venezuela', 'Venezuela'],
    ['cedula_venezolana', 'Venezuela'],
    ['estudios_sunedu', 'Estudios'],
    ['gastos_compras', 'Compras e historial'],
    ['tipo_desconocido', 'Consulta general'],
    ['@Bitxdatabot', 'Consulta general'],
    ['', 'Consulta general'],
    [undefined, 'Consulta general'],
  ];
  for (const [type, label] of cases) {
    assert.equal(friendlyServiceLabel(type), label, `query type ${String(type)}`);
  }

  const { eventId, event, occurredAt, payload } = consultation({ query_type: '@Bitxdatabot' });
  const message = formatAlertMessage({ eventId, event, occurredAt, payload });
  assert.ok(message.includes('Servicio: Consulta general'));
  assert.ok(!message.includes('@Bitxdatabot'));
});

test('SENSITIVE DATA: result fields mask full DNI and grouped phone numbers, even if the payload leaks them', () => {
  const { eventId, event, occurredAt, payload } = consultation({
    search_term: '72****76',
    result_fields: [
      { label: 'DNI', value: '72123476' },
      { label: 'Teléfono', value: '+51 987 654 321' },
      { label: 'Contacto', value: 'Llamar al 987654321 o al 987 654 321' },
      { label: 'DNI alterno', value: 'DNI 72 123 476' },
    ],
  });
  const message = formatAlertMessage({ eventId, event, occurredAt, payload });

  for (const raw of ['72123476', '987654321', '987 654 321', '72 123 476']) {
    assert.ok(!message.includes(raw), `message must not include raw value ${raw}`);
  }
  assert.ok(message.includes('• DNI: 72****76'));
  assert.ok(message.includes('• Teléfono: 51*******21'));
  assert.ok(message.includes('• Contacto: Llamar al 98*****21 o al 98*****21'));
  assert.ok(message.includes('• DNI alterno: DNI 72****76'));
});

test('no_results and failed consultations show friendly status, result, reason and empty result', () => {
  const noResults = formatAlertMessage(
    consultation({
      query_status: 'no_results',
      result: undefined,
      result_fields: [],
      reason: undefined,
    }),
  );
  assert.ok(noResults.includes('Estado: Sin resultados'));
  assert.ok(noResults.includes('Resultado: El servicio no encontró información para el dato consultado.'));
  assert.ok(
    noResults.includes(
      'Motivo: El servicio respondió correctamente, pero no encontró información para el dato consultado.',
    ),
  );
  assert.ok(noResults.includes('Sin datos devueltos.'));

  const failed = formatAlertMessage(
    consultation({
      query_status: 'failed',
      result: undefined,
      result_fields: undefined,
      reason: undefined,
      error_code: 'server_error',
    }),
  );
  assert.ok(failed.includes('Estado: Fallida'));
  assert.ok(failed.includes('Resultado: No se entregaron resultados.'));
  assert.ok(failed.includes('Motivo: No se pudo completar la consulta.'));
  assert.ok(failed.includes('Código de error: server_error'));

  const failedWithReason = formatAlertMessage(
    consultation({
      query_status: 'failed',
      result: 'No se entregaron resultados.',
      reason: 'El servidor no respondió correctamente.',
      result_fields: [],
    }),
  );
  assert.ok(failedWithReason.includes('Motivo: El servidor no respondió correctamente.'));
});

test('missing optional consultation fields degrade gracefully without inventing data', () => {
  const message = formatAlertMessage({
    eventId: 'consult_min_001',
    event: 'CONSULTATION',
    occurredAt: OCCURRED_AT,
    payload: {},
  });
  assert.ok(message.includes('Tipo de consulta: No indicada'));
  assert.ok(message.includes('Dato buscado: No indicado'));
  assert.ok(message.includes('Estado: No indicado'));
  assert.ok(message.includes('Resultado: Sin resumen de resultado.'));
  assert.ok(message.includes('Motivo: No especificado.'));
  assert.ok(message.includes('Servicio: Consulta general'));
  assert.ok(message.includes('Cuenta: No indicada'));
  assert.ok(message.includes('Sin datos devueltos.'));
  assert.ok(!message.includes('Cuota gratuita'));
  assert.ok(!message.includes('Email:'));
});

test('account falls back to account_id when account_label is absent', () => {
  const message = formatAlertMessage(
    consultation({ account_label: undefined, account_id: 7 }),
  );
  assert.ok(message.includes('Cuenta: Cuenta #7'));
});

test('free-search quota line covers consumed, not consumed and partial data', () => {
  const notConsumed = formatAlertMessage(
    consultation({ free_search_consumed: false, free_search_remaining: 5, free_search_limit: 5 }),
  );
  assert.ok(notConsumed.includes('Cuota gratuita: no consumida · restan 5 de 5'));

  const consumedOnly = formatAlertMessage(
    consultation({
      free_search_consumed: true,
      free_search_remaining: undefined,
      free_search_limit: undefined,
    }),
  );
  assert.ok(consumedOnly.includes('Cuota gratuita: consumida'));

  const remainingOnly = formatAlertMessage(
    consultation({
      free_search_consumed: undefined,
      free_search_remaining: 3,
      free_search_limit: undefined,
    }),
  );
  assert.ok(remainingOnly.includes('Cuota gratuita: sin dato de consumo · restan 3'));

  const noQuota = formatAlertMessage(
    consultation({
      free_search_consumed: undefined,
      free_search_remaining: undefined,
      free_search_limit: undefined,
    }),
  );
  assert.ok(!noQuota.includes('Cuota gratuita'));
});

test('result fields are capped for readability and state how many were omitted', () => {
  const result_fields = Array.from({ length: 25 }, (_, i) => ({
    label: `Campo ${i + 1}`,
    value: `Valor ${i + 1}`,
  }));
  const message = formatAlertMessage(consultation({ result_fields }));
  assert.ok(message.includes('• Campo 20: Valor 20'));
  assert.ok(!message.includes('• Campo 21: Valor 21'));
  assert.ok(message.includes('… y 5 campo(s) más.'));
});

test('CONSULTATION report stays within the WhatsApp message limit', () => {
  const result_fields = Array.from({ length: 25 }, (_, i) => ({
    label: `Campo ${i + 1}`.padEnd(80, 'x'),
    value: 'v'.repeat(500),
  }));
  const message = formatAlertMessage(consultation({ result_fields }));
  assert.ok(message.length <= 8000);
  assert.ok(message.includes('Resultado real'));
});

test('GEO_BLOCKED is a supported generic event and renders location, reason and result', () => {
  const message = formatAlertMessage({
    eventId: 'geo_block_abc123',
    event: 'GEO_BLOCKED',
    occurredAt: OCCURRED_AT,
    payload: {
      user_id: 9,
      user_email: 'visitante@ejemplo.com',
      ip: '203.0.113.10',
      location: 'Estados Unidos (US)',
      reason: 'Acceso bloqueado desde fuera de Perú: Estados Unidos (US)',
      result: 'Consulta bloqueada; IP registrada en bloqueos',
      detail: 'Acceso desde fuera de Perú',
    },
  });
  assert.match(message, /ALERTA ADMIN — Acceso bloqueado por ubicación/);
  assert.ok(message.includes('Código: GEO_BLOCKED'));
  assert.ok(message.includes('Ubicación: Estados Unidos (US)'));
  assert.ok(message.includes('Motivo: Acceso bloqueado desde fuera de Perú: Estados Unidos (US)'));
  assert.ok(message.includes('Resultado: Consulta bloqueada; IP registrada en bloqueos'));
  assert.ok(message.includes('Fecha: 27/12/2026 22:08:49 (hora Perú)'));
});

test('generic events do not render provider fallback and scrub bot names in free text', () => {
  const message = formatAlertMessage({
    eventId: 'evt_test_provider_1',
    event: 'TEST_MESSAGE',
    occurredAt: OCCURRED_AT,
    payload: {
      detail: 'Prueba con @Bitxdatabot',
      result: 'Error de SINGDATA_BOT',
      provider: 'InfOrDAtaa1_BoT',
    },
  });
  assert.ok(!message.includes('Bitxdatabot'));
  assert.ok(!message.includes('SINGDATA_BOT'));
  assert.ok(!message.includes('InfOrDAtaa1_BoT'));
  assert.ok(message.includes('[servicio]'));
});

test('generic events still honour the existing templates (PAYMENT keeps its payment provider)', () => {
  const message = formatAlertMessage({
    eventId: 'payment_123',
    event: 'PAYMENT',
    occurredAt: OCCURRED_AT,
    payload: {
      user_id: 5,
      user_email: 'cliente@ejemplo.com',
      plan: 'Plan Premium',
      amount: 19.9,
      currency: 'PEN',
      provider: 'yape',
      reference: 'compra-123',
      credits_added: 100,
      result: 'Pago aprobado y beneficio acreditado',
    },
  });
  assert.match(message, /ALERTA ADMIN — Pago recibido/);
  assert.ok(message.includes('Proveedor: yape'));
  assert.ok(message.includes('Monto:'));
  assert.ok(message.includes('Referencia: compra-123'));
  assert.ok(message.includes('Créditos agregados: +100'));
});

test('formatAlertMessage rejects unsupported events and non-object payloads', () => {
  assert.throws(() => formatAlertMessage({ eventId: 'x', event: 'NOT_AN_EVENT', payload: {} }), /Unsupported alert event/);
  assert.throws(() => formatAlertMessage({ eventId: 'x', event: 'TEST_MESSAGE', payload: [] }), /plain object/);
});

test('formatPeruDateTime renders America/Lima time and rejects invalid dates', () => {
  assert.equal(formatPeruDateTime(OCCURRED_AT), PERU_TIME);
  assert.equal(formatPeruDateTime(new Date('2026-12-28T05:00:00Z')), '28/12/2026 00:00:00');
  assert.throws(() => formatPeruDateTime('not-a-date'), /valid date/);
});
