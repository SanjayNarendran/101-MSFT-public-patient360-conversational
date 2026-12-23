import com.mmm.his.cer.foundation.Processable;
import com.mmm.his.cer.foundation.model.GfcPoa;
import gov.agency.msdrg.model.v2.MsdrgGrouperFlags;
import gov.agency.msdrg.model.v2.MsdrgHac;
import gov.agency.msdrg.model.v2.MsdrgOption;
import gov.agency.msdrg.model.v2.MsdrgRuntimeOption;
import gov.agency.msdrg.model.v2.RuntimeOptions;
import gov.agency.msdrg.model.v2.enumeration.MarkingLogicTieBreaker;
import gov.agency.msdrg.model.v2.enumeration.MsdrgAffectDrgOptionFlag;
import gov.agency.msdrg.model.v2.enumeration.MsdrgDischargeStatus;
import gov.agency.msdrg.model.v2.enumeration.MsdrgHospitalStatusOptionFlag;
import gov.agency.msdrg.model.v2.enumeration.MsdrgProcedureHacUsage;
import gov.agency.msdrg.model.v2.enumeration.MsdrgSex;
import gov.agency.msdrg.model.v2.transfer.MsdrgClaim;
import gov.agency.msdrg.model.v2.transfer.input.MsdrgInput;
import gov.agency.msdrg.model.v2.transfer.input.MsdrgInputDxCode;
import gov.agency.msdrg.model.v2.transfer.input.MsdrgInputPrCode;
import gov.agency.msdrg.model.v2.transfer.output.MsdrgOutputData;
import gov.agency.msdrg.model.v2.transfer.output.MsdrgOutputDxCode;
import gov.agency.msdrg.model.v2.transfer.output.MsdrgOutputPrCode;
import gov.cms.editor.mce.MceComponent;
import gov.cms.editor.mce.model.MceDiagnosisCode;
import gov.cms.editor.mce.model.MceProcedureCode;
import gov.cms.editor.mce.model.enums.Edit;
import gov.cms.editor.mce.transfer.MceOutput;
import gov.cms.editor.mce.transfer.MceRecord;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.lang.reflect.Constructor;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * Reads one claim per line as JSON from standard input and writes one result per line as JSON.
 *
 * <p>Grouping runs CMS's MS-DRG reference implementation (the versioned MsdrgComponent classes in
 * msdrg-core); edits run CMS's Medicare Code Editor. A line {"cmd":"ping"} answers {"pong":true}.
 */
public final class GrouperCli {

  private static final Map<Integer, Processable<MsdrgClaim, ?, ?>> COMPONENTS = new HashMap<>();
  private static MceComponent mce;

  private GrouperCli() {}

  public static void main(String[] args) throws Exception {
    BufferedReader in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
    PrintStream out = new PrintStream(System.out, false, "UTF-8");
    String line;
    while ((line = in.readLine()) != null) {
      line = line.trim();
      if (line.isEmpty()) {
        continue;
      }
      String result;
      try {
        @SuppressWarnings("unchecked")
        Map<String, Object> req = (Map<String, Object>) Json.parse(line);
        if ("ping".equals(req.get("cmd"))) {
          result = "{\"pong\":true}";
        } else {
          result = Json.write(group(req));
        }
      } catch (Throwable t) {
        Map<String, Object> err = new LinkedHashMap<>();
        err.put("error", t.getClass().getSimpleName() + ": " + t.getMessage());
        result = Json.write(err);
      }
      out.println(result);
      out.flush();
    }
  }

  static int grouperVersion(Object v) {
    String s = String.valueOf(v == null ? "v44" : v).trim().toLowerCase().replace("v", "");
    switch (s) {
      case "43": case "43.0": case "430": return 430;
      case "43.1": case "431": return 431;
      case "44": case "44.0": case "440": return 440;
      default: throw new IllegalArgumentException("no CMS grouper software for version " + v);
    }
  }

  @SuppressWarnings("unchecked")
  static Processable<MsdrgClaim, ?, ?> component(int version) throws Exception {
    Processable<MsdrgClaim, ?, ?> c = COMPONENTS.get(version);
    if (c == null) {
      MsdrgRuntimeOption runtime = new MsdrgRuntimeOption();
      RuntimeOptions options = new RuntimeOptions();
      options.setPoaReportingExempt(MsdrgHospitalStatusOptionFlag.NON_EXEMPT);
      options.setComputeAffectDrg(MsdrgAffectDrgOptionFlag.COMPUTE);
      options.setMarkingLogicTieBreaker(MarkingLogicTieBreaker.CLINICAL_SIGNIFICANCE);
      runtime.put(MsdrgOption.RUNTIME_OPTION_FLAGS, options);
      Class<?> cls = Class.forName("gov.agency.msdrg.v" + version + ".MsdrgComponent");
      Constructor<?> ctor = cls.getConstructor(MsdrgRuntimeOption.class);
      c = (Processable<MsdrgClaim, ?, ?>) ctor.newInstance(runtime);
      COMPONENTS.put(version, c);
    }
    return c;
  }

  static GfcPoa poa(Object v) {
    if (v == null) {
      return GfcPoa.BLANK;
    }
    String s = String.valueOf(v).trim().toUpperCase();
    if (s.isEmpty()) {
      return GfcPoa.BLANK;
    }
    if (s.equals("1")) {
      return GfcPoa.ONE;
    }
    return GfcPoa.fromChar(s.charAt(0), GfcPoa.INVALID);
  }

  static String code(Object v) {
    if (v instanceof Map) {
      Object c = ((Map<?, ?>) v).get("code");
      return c == null ? "" : String.valueOf(c).replace(".", "").trim().toUpperCase();
    }
    return v == null ? "" : String.valueOf(v).replace(".", "").trim().toUpperCase();
  }

  static Object poaOf(Object v) {
    return v instanceof Map ? ((Map<?, ?>) v).get("poa") : null;
  }

  static int intOf(Object v, int dflt) {
    if (v == null) {
      return dflt;
    }
    if (v instanceof Number) {
      return ((Number) v).intValue();
    }
    String s = String.valueOf(v).trim();
    return s.isEmpty() ? dflt : (int) Double.parseDouble(s);
  }

  static MsdrgSex sex(Object v) {
    String s = v == null ? "" : String.valueOf(v).trim().toUpperCase();
    if (s.startsWith("F") || s.equals("2")) {
      return MsdrgSex.FEMALE;
    }
    if (s.startsWith("M") || s.equals("1")) {
      return MsdrgSex.MALE;
    }
    return MsdrgSex.UNKNOWN;
  }

  static int mceSex(MsdrgSex s) {
    return s == MsdrgSex.FEMALE ? 2 : s == MsdrgSex.MALE ? 1 : 0;
  }

  static MsdrgDischargeStatus status(int v) {
    for (MsdrgDischargeStatus s : MsdrgDischargeStatus.values()) {
      if (s.intValue() == v) {
        return s;
      }
    }
    return MsdrgDischargeStatus.NONE;
  }

  @SuppressWarnings("unchecked")
  static List<Object> list(Object v) {
    return v instanceof List ? (List<Object>) v : new ArrayList<>();
  }

  static Map<String, Object> group(Map<String, Object> req) throws Exception {
    int version = grouperVersion(req.get("version"));
    MsdrgSex sex = sex(req.get("sex"));
    int age = intOf(req.get("age"), 0);
    int dstat = intOf(req.get("discharge_status"), 1);

    Object pdxObj = req.get("pdx");
    String pdx = code(pdxObj);
    Object pdxPoa = req.containsKey("pdx_poa") ? req.get("pdx_poa") : poaOf(pdxObj);
    Object admitObj = req.get("admit_dx");
    String admit = admitObj == null ? pdx : code(admitObj);

    List<MsdrgInputDxCode> sdx = new ArrayList<>();
    for (Object o : list(req.get("sdx"))) {
      sdx.add(new MsdrgInputDxCode(code(o), poa(poaOf(o))));
    }
    List<MsdrgInputPrCode> px = new ArrayList<>();
    for (Object o : list(req.get("px"))) {
      px.add(new MsdrgInputPrCode(code(o)));
    }

    MsdrgInput input = MsdrgInput.builder()
        .withPrincipalDiagnosisCode(new MsdrgInputDxCode(pdx, poa(pdxPoa)))
        .withAdmissionDiagnosisCode(new MsdrgInputDxCode(admit, GfcPoa.Y))
        .withSecondaryDiagnosisCodes(sdx)
        .withProcedureCodes(px)
        .withAgeInYears(age)
        .withAgeDaysAdmit(intOf(req.get("age_days_admit"), 0))
        .withAgeDaysDischarge(intOf(req.get("age_days_discharge"), 0))
        .withSex(sex)
        .withDischargeStatus(status(dstat))
        .build();
    MsdrgClaim claim = new MsdrgClaim(input);
    component(version).process(claim);
    Optional<MsdrgOutputData> maybe = claim.getOutput();
    if (!maybe.isPresent()) {
      throw new IllegalStateException("grouper returned no output");
    }
    MsdrgOutputData o = maybe.get();

    Map<String, Object> r = new LinkedHashMap<>();
    r.put("id", req.get("id"));
    r.put("grouper", "cms_java");
    r.put("version", "v" + (version / 10) + (version % 10 == 0 ? "" : "." + (version % 10)));
    r.put("drg", String.format("%03d", o.getFinalDrg().getValue()));
    r.put("drg_title", o.getFinalDrg().getDescription());
    r.put("mdc", String.format("%02d", o.getFinalMdc().getValue()));
    r.put("mdc_title", o.getFinalMdc().getDescription());
    r.put("base_drg", String.format("%03d", o.getFinalBaseDrg().getValue()));
    r.put("med_surg", String.valueOf(o.getFinalMedSugType()));
    r.put("return_code", String.valueOf(o.getFinalGrc()));
    r.put("severity", String.valueOf(o.getFinalSeverity()));

    Map<String, Object> init = new LinkedHashMap<>();
    init.put("drg", String.format("%03d", o.getInitialDrg().getValue()));
    init.put("mdc", String.format("%02d", o.getInitialMdc().getValue()));
    init.put("return_code", String.valueOf(o.getInitialGrc()));
    init.put("severity", String.valueOf(o.getInitialSeverity()));
    r.put("initial", init);

    MsdrgGrouperFlags flags = o.getGrouperFlags();
    Map<String, Object> hac = new LinkedHashMap<>();
    hac.put("status", String.valueOf(flags.getHacStatusValue()));
    hac.put("categories", flags.getNumHacCategoriesSatisfied());
    r.put("hac", hac);
    r.put("sdx_cc_mcc_final", String.valueOf(flags.getFinalDrgSecondaryDxCcMcc()));
    r.put("sdx_cc_mcc_initial", String.valueOf(flags.getInitialDrgSecondaryDxCcMcc()));
    r.put("admit_dx_flag", String.valueOf(flags.getAdmitDxGrouperFlag()));

    r.put("pdx", dxOut(o.getPdxOutput()));
    List<Object> sdxOut = new ArrayList<>();
    for (MsdrgOutputDxCode d : o.getSdxOutput()) {
      sdxOut.add(dxOut(d));
    }
    r.put("sdx", sdxOut);
    List<Object> pxOut = new ArrayList<>();
    for (MsdrgOutputPrCode p : o.getProcOutput()) {
      Map<String, Object> m = new LinkedHashMap<>();
      m.put("code", p.getInputPrCode().getValue());
      m.put("recognized", p.isProcedureRecognizedByGrouper());
      m.put("or", p.isProcedureIsOperatingRoomProcedure());
      m.put("affects_drg", String.valueOf(p.getProcedureAffectsDrg()));
      List<Object> hu = new ArrayList<>();
      for (MsdrgProcedureHacUsage u : p.getHacUsage()) {
        if (u != MsdrgProcedureHacUsage.HAC_NOT_USED && u != MsdrgProcedureHacUsage.BLANK) {
          hu.add(String.valueOf(u));
        }
      }
      m.put("hac_usage", hu);
      pxOut.add(m);
    }
    r.put("px", pxOut);

    if (!Boolean.FALSE.equals(req.get("mce"))) {
      r.put("mce", runMce(req, pdx, pdxPoa, admit, sex, age, dstat));
    }
    return r;
  }

  static Map<String, Object> dxOut(MsdrgOutputDxCode d) {
    Map<String, Object> m = new LinkedHashMap<>();
    m.put("code", d.getInputDxCode().getValue());
    m.put("poa", String.valueOf(d.getInputDxCode().getPoa().charValue()).trim());
    m.put("recognized", d.isDiagnosisRecognizedByGrouper());
    m.put("severity_final", String.valueOf(d.getFinalSeverityUsage()));
    m.put("severity_initial", String.valueOf(d.getInitialSeverityUsage()));
    m.put("affects_drg", String.valueOf(d.getDiagnosisAffectsDrg()));
    m.put("poa_error", String.valueOf(d.getPoaErrorCode()));
    List<Object> hacs = new ArrayList<>();
    for (MsdrgHac h : d.getHacs()) {
      Map<String, Object> hm = new LinkedHashMap<>();
      hm.put("hac", h.getHacNumber());
      hm.put("list", h.getHacList());
      hm.put("status", String.valueOf(h.getHacStatus()));
      hm.put("title", h.getDescription());
      hacs.add(hm);
    }
    m.put("hacs", hacs);
    return m;
  }

  static Map<String, Object> runMce(Map<String, Object> req, String pdx, Object pdxPoa, String admit,
      MsdrgSex sex, int age, int dstat) {
    if (mce == null) {
      mce = new MceComponent();
    }
    String date = String.valueOf(req.getOrDefault("discharge_date", "")).replace("-", "");
    MceRecord rec = MceRecord.builder()
        .withDischargeDate(date)
        .withIcdVersion(0)
        .withAdmitDiagnosis(new MceDiagnosisCode(admit))
        .withAgeYears(age)
        .withSex(mceSex(sex))
        .withDischargeStatus(dstat)
        .withLengthOfStay(intOf(req.get("los"), 1))
        .build();
    List<MceDiagnosisCode> dxCodes = new ArrayList<>();
    MceDiagnosisCode p = new MceDiagnosisCode(pdx, poa(pdxPoa), true);
    rec.addCode(p);
    dxCodes.add(p);
    for (Object o : list(req.get("sdx"))) {
      MceDiagnosisCode s = new MceDiagnosisCode(code(o), poa(poaOf(o)), false);
      rec.addCode(s);
      dxCodes.add(s);
    }
    List<MceProcedureCode> pxCodes = new ArrayList<>();
    for (Object o : list(req.get("px"))) {
      MceProcedureCode pc = new MceProcedureCode(code(o));
      rec.addCode(pc);
      pxCodes.add(pc);
    }
    mce.process(rec);
    MceOutput out = rec.getMceOutput();
    Map<String, Object> m = new LinkedHashMap<>();
    m.put("version", out.getVersionUsed());
    m.put("edit_type", String.valueOf(out.getEditType()));
    Map<String, Object> counts = new LinkedHashMap<>();
    for (Map.Entry<Edit, Integer> e : out.getEditCounter().entrySet()) {
      if (e.getValue() != null && e.getValue() > 0) {
        counts.put(String.valueOf(e.getKey()), e.getValue());
      }
    }
    m.put("edits", counts);
    List<Object> codeEdits = new ArrayList<>();
    for (MceDiagnosisCode d : dxCodes) {
      if (!d.getEdits().isEmpty()) {
        Map<String, Object> ce = new LinkedHashMap<>();
        ce.put("code", d.getValue());
        ce.put("kind", d.isPrincipalDiagnosis() ? "pdx" : "sdx");
        List<Object> names = new ArrayList<>();
        for (Edit e : d.getEdits()) {
          names.add(String.valueOf(e));
        }
        ce.put("edits", names);
        codeEdits.add(ce);
      }
    }
    for (MceProcedureCode pc : pxCodes) {
      if (!pc.getEdits().isEmpty()) {
        Map<String, Object> ce = new LinkedHashMap<>();
        ce.put("code", pc.getValue());
        ce.put("kind", "px");
        List<Object> names = new ArrayList<>();
        for (Edit e : pc.getEdits()) {
          names.add(String.valueOf(e));
        }
        ce.put("edits", names);
        codeEdits.add(ce);
      }
    }
    m.put("code_edits", codeEdits);
    return m;
  }

  /** A small JSON reader and writer, enough for the claim lines. */
  static final class Json {
    private final String s;
    private int i;

    private Json(String s) {
      this.s = s;
    }

    static Object parse(String text) {
      Json j = new Json(text);
      j.ws();
      Object v = j.value();
      j.ws();
      if (j.i != j.s.length()) {
        throw new IllegalArgumentException("trailing characters at " + j.i);
      }
      return v;
    }

    private void ws() {
      while (i < s.length() && Character.isWhitespace(s.charAt(i))) {
        i++;
      }
    }

    private Object value() {
      ws();
      char c = s.charAt(i);
      if (c == '{') {
        Map<String, Object> m = new LinkedHashMap<>();
        i++;
        ws();
        if (s.charAt(i) == '}') {
          i++;
          return m;
        }
        while (true) {
          ws();
          String k = str();
          ws();
          expect(':');
          Object v = value();
          m.put(k, v);
          ws();
          if (s.charAt(i) == ',') {
            i++;
            continue;
          }
          expect('}');
          return m;
        }
      }
      if (c == '[') {
        List<Object> l = new ArrayList<>();
        i++;
        ws();
        if (s.charAt(i) == ']') {
          i++;
          return l;
        }
        while (true) {
          l.add(value());
          ws();
          if (s.charAt(i) == ',') {
            i++;
            continue;
          }
          expect(']');
          return l;
        }
      }
      if (c == '"') {
        return str();
      }
      if (s.startsWith("true", i)) {
        i += 4;
        return Boolean.TRUE;
      }
      if (s.startsWith("false", i)) {
        i += 5;
        return Boolean.FALSE;
      }
      if (s.startsWith("null", i)) {
        i += 4;
        return null;
      }
      int st = i;
      while (i < s.length() && "+-0123456789.eE".indexOf(s.charAt(i)) >= 0) {
        i++;
      }
      String num = s.substring(st, i);
      if (num.isEmpty()) {
        throw new IllegalArgumentException("bad JSON at " + st);
      }
      if (num.contains(".") || num.contains("e") || num.contains("E")) {
        return Double.parseDouble(num);
      }
      return Long.parseLong(num);
    }

    private void expect(char c) {
      if (s.charAt(i) != c) {
        throw new IllegalArgumentException("expected '" + c + "' at " + i);
      }
      i++;
    }

    private String str() {
      expect('"');
      StringBuilder b = new StringBuilder();
      while (true) {
        char c = s.charAt(i++);
        if (c == '"') {
          return b.toString();
        }
        if (c == '\\') {
          char e = s.charAt(i++);
          switch (e) {
            case 'n': b.append('\n'); break;
            case 't': b.append('\t'); break;
            case 'r': b.append('\r'); break;
            case 'b': b.append('\b'); break;
            case 'f': b.append('\f'); break;
            case 'u':
              b.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
              i += 4;
              break;
            default: b.append(e);
          }
        } else {
          b.append(c);
        }
      }
    }

    static String write(Object v) {
      StringBuilder b = new StringBuilder();
      write(b, v);
      return b.toString();
    }

    private static void write(StringBuilder b, Object v) {
      if (v == null) {
        b.append("null");
      } else if (v instanceof String) {
        quote(b, (String) v);
      } else if (v instanceof Number || v instanceof Boolean) {
        b.append(v);
      } else if (v instanceof Map) {
        b.append('{');
        boolean first = true;
        for (Map.Entry<?, ?> e : ((Map<?, ?>) v).entrySet()) {
          if (!first) {
            b.append(',');
          }
          first = false;
          quote(b, String.valueOf(e.getKey()));
          b.append(':');
          write(b, e.getValue());
        }
        b.append('}');
      } else if (v instanceof List) {
        b.append('[');
        boolean first = true;
        for (Object o : (List<?>) v) {
          if (!first) {
            b.append(',');
          }
          first = false;
          write(b, o);
        }
        b.append(']');
      } else {
        quote(b, String.valueOf(v));
      }
    }

    private static void quote(StringBuilder b, String s) {
      b.append('"');
      for (int k = 0; k < s.length(); k++) {
        char c = s.charAt(k);
        switch (c) {
          case '"': b.append("\\\""); break;
          case '\\': b.append("\\\\"); break;
          case '\n': b.append("\\n"); break;
          case '\r': b.append("\\r"); break;
          case '\t': b.append("\\t"); break;
          default:
            if (c < 0x20) {
              b.append(String.format("\\u%04x", (int) c));
            } else {
              b.append(c);
            }
        }
      }
      b.append('"');
    }
  }
}
