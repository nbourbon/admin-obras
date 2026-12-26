# Cesiones entre socios

Desde **Participantes → Gestionar cesiones y pagos privados** o **Acuerdos**, un administrador puede simular y guardar un borrador. El borrador no crea usuarios, cambia porcentajes ni envía correos. La confirmación vuelve a verificar la composición y envía las invitaciones correspondientes. Si cambia el proyecto, hay que revisar nuevamente el borrador.

## Importes y cuotas

El capital cedido es el valor de referencia de la parte que se vende. El precio es el total a cobrar. Para excluir a un comprador del descuento, desmarcá su casilla. Si el acuerdo fija un importe exacto para esa participación, usá también el campo de capital fijo. El resto se distribuye por puntos adquiridos. Las diferencias de centavos se asignan por restos mayores con desempate estable. Para imponer otros precios hay que completar todos los precios manuales y conciliar la suma.

Las cuotas pueden vencer a la firma, en fechas fijas o quedar sin plazo. Dejá los importes vacíos para dividir en cuotas iguales. La reprogramación exige motivo, conserva el plan anterior y protege las cuotas pagadas. Para una fecha de firma pendiente, las cuotas a la firma no vencen hasta registrarla.

Cada comprador ve sus obligaciones. El vendedor ve los créditos de ese acuerdo. Los administradores pueden registrar pagos de terceros directamente. Los pagos propios, incluso de administradores, requieren confirmación del vendedor u otro administrador. Si se retira el acceso al vendedor, asegurá que haya otro administrador para validar los pagos propios. Se puede volver a habilitar el acceso limitado. Los importes pendientes de revisión reservan saldo. El saldo confirmado cambia al aprobar o revertir. Se prioriza la cuota elegida y luego las demás en orden del plan. En pagos cruzados se ingresa la cotización en pesos por dólar.

## Vigencia y acceso

La fecha operativa es independiente de la firma. El primer acceso autenticado de cualquier miembro de la obra desde el día indicado (Buenos Aires) aplica el cambio en una transacción antes de verificar permisos. Solo se admite una cesión programada por obra a la vez. Mientras esté programada se protege la composición. Los gastos se reparten por su fecha de calendario. Un comprobante anterior al corte conserva los porcentajes de ese período. Los períodos cerrados por el rebalanceo tradicional mantienen sus restricciones. Se bloquean los cortes que contradicen gastos registrados, los cambios de fecha entre composiciones y la carga anticipada de gastos de un período programado.

El invitado puede aceptar antes del alta y consultar su acuerdo si el administrador habilitó esa opción. La participación económica rige desde el corte, aunque todavía falte aceptar la invitación para entrar. En una venta total se desactiva la membresía en la obra y se conserva la cuenta global. **Mis acuerdos y cobros** en el selector permite acceder sin membresía activa. El administrador puede quitar acceso, mantener historial limitado o finalizar el acceso cuando se cancela el saldo. La reversión de un pago puede volver a habilitar el acceso sujeto al saldo.

La cancelación conserva historial. La reversión operativa exige resolver pagos y no permite sobrescribir gastos, aportes ni cambios posteriores. Si ya hubo movimientos, se debe conciliar el historial y registrar una operación compensatoria con otro corte.

## Datos y despliegue

El backend crea las tablas participation_agreements y agreement_evidence mediante el arranque habitual. PostgreSQL activa RLS al crearlas. El backend debe operar como propietario de estas tablas o con el rol de servicio adecuado. No se publican políticas para clientes directos. Los comprobantes y documentos se guardan en la base con descarga autenticada (PDF, JPG o PNG de hasta 3 MB). Incluir ambas tablas en los respaldos. Para volver a una versión anterior del código con cesiones vigentes, primero conciliar membresías y saldos. No borrar las tablas.

Las cantidades de la API se expresan en centavos y los porcentajes en puntos básicos. El capital atribuido aplica la composición vigente al total de gastos acumulados en moneda base. El capital de referencia contractual se informa aparte. El costo comprometido y los desembolsos netos se muestran por moneda sin sumar pesos y dólares. Los aportes reales se atribuyen al aportante o pagador, excluyendo ajustes y anticipos ya absorbidos. Los pagos privados no generan ingresos ni egresos de caja.

Las pruebas en tests/test_agreements.py y tests/test_transfer_quote.py usan datos ficticios. El despliegue no crea acuerdos ni modifica automáticamente la composición de una obra sin una cesión confirmada.
