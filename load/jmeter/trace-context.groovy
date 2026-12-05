// JSR223 PreProcessor (Groovy) for every HTTP sampler of a capacity run.
// Adds W3C trace context and the test baggage so that every request can be found in traces, logs, metrics and audit,
// and classified as test traffic. Values come from JMeter properties set by the run manifest, never from the plan file.
//   -Jrun.id=cap-2027-03-04-01 -Jtest.window.id=TW-0042 -Jtest.kind=capacity
import org.apache.jmeter.protocol.http.control.Header
import java.security.SecureRandom

def rnd = new SecureRandom()
def hex = { int n -> def b = new byte[n]; rnd.nextBytes(b); b.encodeHex().toString() }
def traceId = hex(16)
def spanId = hex(8)
def flow = vars.get('oaef.flow') ?: sampler.getName().tokenize(' ')[0]

def hm = sampler.getHeaderManager()
hm.removeHeaderNamed('traceparent')
hm.removeHeaderNamed('baggage')
hm.add(new Header('traceparent', "00-${traceId}-${spanId}-01"))
hm.add(new Header('baggage', [
    "cicd.pipeline.run.id=${props.get('run.id') ?: 'unset'}",
    "oaef.test.window.id=${props.get('test.window.id') ?: 'unset'}",
    "oaef.test.kind=${props.get('test.kind') ?: 'capacity'}",
    "test.case.name=${URLEncoder.encode(flow, 'UTF-8')}"
].join(',')))
vars.put('trace_id', traceId)   // written to the raw per-request record (sample variables) for the evidence archive
