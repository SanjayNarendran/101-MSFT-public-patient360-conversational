import gov.agency.msdrg.access.DataBlob;
import gov.agency.msdrg.model.v2.MsdrgRuntimeOption;
import gov.agency.msdrg.model.v2.access.ClusterChoices;
import gov.agency.msdrg.model.v2.access.ClusterParts;
import gov.agency.msdrg.model.v2.access.HacFormula;
import gov.agency.msdrg.model.v2.access.MsdrgDrgFormula;
import java.io.BufferedWriter;
import java.io.FileOutputStream;
import java.io.OutputStreamWriter;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.zip.GZIPOutputStream;

/**
 * Writes the grouping data of one MS-DRG version from CMS's grouper data file as gzipped JSON, so the
 * Python grouper (ccc.drg.pygrouper) runs the same formulas on the same code attributes.
 *
 * <p>Usage: GrouperExport VERSION OUT.json.gz (VERSION as 430, 431 or 440).
 */
public final class GrouperExport {

  private GrouperExport() {}

  private static final Map<String, Integer> LIST_INDEX = new HashMap<>();
  private static final List<List<String>> LISTS = new ArrayList<>();

  static int intern(Collection<String> values) {
    List<String> sorted = new ArrayList<>(new TreeSet<>(values));
    String key = String.join("\u0001", sorted);
    Integer idx = LIST_INDEX.get(key);
    if (idx == null) {
      idx = LISTS.size();
      LISTS.add(sorted);
      LIST_INDEX.put(key, idx);
    }
    return idx;
  }

  @SuppressWarnings("unchecked")
  static Set<String> keys(Object rangeMap) {
    Set<String> out = new TreeSet<>();
    for (Object e : (Iterable<Object>) rangeMap) {
      out.add(String.valueOf(((Map.Entry<Object, Object>) e).getKey()));
    }
    return out;
  }

  static Object field(Object o, String name) throws Exception {
    Field f = o.getClass().getDeclaredField(name);
    f.setAccessible(true);
    return f.get(o);
  }

  static boolean inVersion(Object rangeMap, String key, int version) throws Exception {
    Method m = rangeMap.getClass().getMethod("containsRangeKey", Object.class, int.class);
    return (Boolean) m.invoke(rangeMap, key, version);
  }

  public static void main(String[] args) throws Exception {
    int v = Integer.parseInt(args[0]);
    DataBlob d = DataBlob.getInstance(new MsdrgRuntimeOption());
    Map<String, Object> root = new LinkedHashMap<>();
    root.put("version", v);

    Map<String, Object> formulas = new TreeMap<>();
    for (int mdc = 0; mdc <= 30; mdc++) {
      List<Object> rows = new ArrayList<>();
      for (MsdrgDrgFormula f : d.getDrgFormulasForMdc(mdc, v)) {
        List<Object> r = new ArrayList<>();
        r.add(f.getRank());
        r.add(f.getBaseDrg());
        r.add(f.getDrg());
        r.add(f.getSurgical());
        r.add(f.getReRouteMdcId());
        r.add(f.getDrgSeverity());
        r.add(new ArrayList<>(new TreeSet<>(f.getSeveritySuppressionOperand())));
        r.add(f.getFormula());
        rows.add(r);
      }
      if (!rows.isEmpty()) {
        formulas.put(String.valueOf(mdc), rows);
      }
    }
    root.put("formulas", formulas);

    Map<String, Object> hacFormulas = new TreeMap<>();
    Map<String, Object> hacTitles = new TreeMap<>();
    for (int h = 1; h <= 20; h++) {
      List<Object> fs = new ArrayList<>();
      for (HacFormula f : d.getHacFormulas(h, v)) {
        fs.add(f.getFormula());
      }
      if (!fs.isEmpty()) {
        hacFormulas.put(String.valueOf(h), fs);
      }
      final int hk = h;
      d.getHacDescription(h, v).ifPresent(t -> hacTitles.put(String.valueOf(hk), t));
    }
    root.put("hac_formulas", hacFormulas);
    root.put("hac_titles", hacTitles);

    Map<String, Object> drgTitles = new TreeMap<>();
    Map<String, Object> baseTitles = new TreeMap<>();
    for (int drg = 1; drg <= 999; drg++) {
      final int k = drg;
      d.getDrgDescription(drg, v).ifPresent(t -> drgTitles.put(String.format("%03d", k), t));
      d.getBaseDrgDescription(drg, v).ifPresent(t -> baseTitles.put(String.format("%03d", k), t));
    }
    Map<String, Object> mdcTitles = new TreeMap<>();
    for (int mdc = 0; mdc <= 30; mdc++) {
      final int k = mdc;
      d.getMdcDescription(mdc, v).ifPresent(t -> mdcTitles.put(String.format("%02d", k), t));
    }
    root.put("drg_titles", drgTitles);
    root.put("base_drg_titles", baseTitles);
    root.put("mdc_titles", mdcTitles);

    Object dxMap = field(d, "diagnosisAll");
    Map<String, Object> dx = new TreeMap<>();
    for (String code : keys(dxMap)) {
      if (!inVersion(dxMap, code, v)) {
        continue;
      }
      List<Object> r = new ArrayList<>();
      r.add(d.getCodeMdc(code, v).orElse(-1));
      r.add(d.getCodeSeverity(code, v).orElse("NCC"));
      r.add(intern(d.getDxAttributes(code, v)));
      r.add(intern(d.getDxCatAttributes(code, v)));
      r.add(intern(d.getDxHacAttributes(code, v)));
      r.add(intern(d.getExclusionsForCode(code, v)));
      Map<Integer, Integer> g = d.getCodeGenderMdcs(code, v);
      Map<String, Object> gm = new TreeMap<>();
      for (Map.Entry<Integer, Integer> e : g.entrySet()) {
        gm.put(String.valueOf(e.getKey()), e.getValue());
      }
      r.add(gm);
      Optional<Integer> clin = d.getClinicalSignificance(code, v);
      r.add(clin.orElse(null));
      List<String> hacNums = new ArrayList<>();
      for (Integer h : d.getHacNumbers(code, v)) {
        hacNums.add(String.valueOf(h));
      }
      r.add(hacNums);
      r.add(intern(d.getHacOperands(code, v)));
      dx.put(code, r);
    }
    root.put("dx", dx);

    Object prMap = field(d, "procedureAttributes");
    Map<String, Object> px = new TreeMap<>();
    for (String code : keys(prMap)) {
      if (!inVersion(prMap, code, v)) {
        continue;
      }
      List<Object> r = new ArrayList<>();
      r.add(intern(d.getPrAttributes(code, v)));
      List<String> cids = d.getClusterId(code, v);
      r.add(intern(cids == null ? new ArrayList<>() : cids));
      px.put(code, r);
    }
    root.put("px", px);

    Object clMap = field(d, "clusterInformation");
    Map<String, Object> clusters = new TreeMap<>();
    for (String cid : keys(clMap)) {
      Optional<ClusterParts> parts = d.getClusterParts(cid, v);
      if (!parts.isPresent()) {
        continue;
      }
      Map<String, Object> c = new LinkedHashMap<>();
      c.put("mdcs", new ArrayList<>(new TreeSet<>(parts.get().getSuppressionMdcs())));
      ClusterChoices ch = parts.get().getChoices();
      @SuppressWarnings("unchecked")
      Map<Integer, Map<String, String>> choices = (Map<Integer, Map<String, String>>) field(ch, "choices");
      Map<String, Object> cm = new TreeMap<>();
      for (Map.Entry<Integer, Map<String, String>> e : choices.entrySet()) {
        cm.put(String.valueOf(e.getKey()), new ArrayList<>(new TreeSet<>(e.getValue().keySet())));
      }
      c.put("choices", cm);
      clusters.put(cid, c);
    }
    root.put("clusters", clusters);
    root.put("lists", LISTS);

    try (BufferedWriter w = new BufferedWriter(new OutputStreamWriter(
        new GZIPOutputStream(new FileOutputStream(args[1])), StandardCharsets.UTF_8))) {
      w.write(GrouperCli.Json.write(root));
    }
    System.out.println("{\"version\":" + v + ",\"dx\":" + dx.size() + ",\"px\":" + px.size()
        + ",\"clusters\":" + clusters.size() + ",\"lists\":" + LISTS.size() + "}");
  }
}
